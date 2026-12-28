"""Update configured ComfyUI extensions; restart remains Manager-owned."""
import asyncio
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from server import PromptServer

from .restart_button import BOOT_ID

ROOT = Path(__file__).resolve().parent
CUSTOM_NODES = ROOT.parent.resolve()
EXTENSIONS_FILE = CUSTOM_NODES / "extensions.txt"
BRANCHES_FILE = CUSTOM_NODES / "branches.txt"
logger = logging.getLogger(__name__)
_lock = asyncio.Lock()


def configured_branches():
    if not BRANCHES_FILE.exists():
        return []
    branches = []
    for raw in BRANCHES_FILE.read_text(encoding="utf-8").splitlines():
        branch = raw.strip()
        if not branch or branch.startswith("#"):
            continue
        if branch.startswith("-") or branch == "HEAD":
            raise ValueError(f"Invalid branch name: {branch!r}")
        if branch not in branches:
            branches.append(branch)
    return branches


async def run_git(root, env, *args, timeout=120, check=True):
    process = await asyncio.create_subprocess_exec(
        'git', '-C', str(root), *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env)
    try:
        output, error = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.communicate()
        raise
    output = output.decode('utf-8', errors='replace').strip()
    error = error.decode('utf-8', errors='replace').strip()
    if check and process.returncode:
        raise RuntimeError('\n'.join(part for part in (output, error) if part)
                           or f'git {args[0]} exited with {process.returncode}')
    return process.returncode, output, error


async def repository_head(root, env):
    _, output, _ = await run_git(root, env, 'rev-parse', '--verify', 'HEAD', timeout=15)
    return output


async def current_branch(root, env):
    rc, branch, _ = await run_git(root, env, 'symbolic-ref', '--quiet', '--short', 'HEAD',
                                  timeout=15, check=False)
    return branch if rc == 0 else None


async def select_remote_branch(root, env, branches, current):
    if not branches:
        return None, None
    for branch in branches:
        rc, _, _ = await run_git(root, env, 'check-ref-format', f'refs/heads/{branch}',
                                  timeout=15, check=False)
        if rc:
            raise RuntimeError(f'Invalid branch in branches.txt: {branch!r}')
    _, output, _ = await run_git(root, env, 'remote', timeout=15)
    remotes = output.splitlines()
    remote = 'origin' if 'origin' in remotes else None
    if remote is None and current:
        _, upstream, _ = await run_git(root, env, 'config', '--get',
                                       f'branch.{current}.remote', timeout=15, check=False)
        if upstream in remotes:
            remote = upstream
    if remote is None and len(remotes) == 1:
        remote = remotes[0]
    if remote is None:
        return None, None
    # Ask the remote directly: a single-branch clone may not have remote refs
    # for the other branches locally. Never mistake a network failure for absence.
    _, output, _ = await run_git(root, env, 'ls-remote', '--heads', '--refs', remote)
    available = {line.split('\t', 1)[1] for line in output.splitlines() if '\t' in line}
    selected = next((branch for branch in branches if f'refs/heads/{branch}' in available), None)
    return remote, selected


async def pull_repository(root, branches=()):
    root = root.resolve()
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    _, top, _ = await run_git(root, env, 'rev-parse', '--show-toplevel', timeout=15)
    if Path(top).resolve() != root:
        raise RuntimeError('The extension directory must be its own Git checkout')
    before = await repository_head(root, env)
    before_branch = await current_branch(root, env)
    remote, selected = await select_remote_branch(root, env, branches, before_branch)
    logs = []
    if selected is None:
        # Keep the existing behavior for repositories not offering a priority branch.
        _, output, error = await run_git(root, env, 'pull', '--ff-only')
        if branches:
            logs.append('No preferred remote branch found; updating current branch.')
        logs.extend(part for part in (output, error) if part)
    else:
        if before_branch != selected:
            _, dirty, _ = await run_git(root, env, 'status', '--porcelain', '--untracked-files=no', timeout=15)
            if dirty:
                raise RuntimeError(f'Cannot switch to {selected!r}: tracked local changes are present')
        remote_ref = f'refs/remotes/{remote}/{selected}'
        _, output, error = await run_git(root, env, 'fetch', '--no-tags', remote,
                                           f'+refs/heads/{selected}:{remote_ref}')
        logs.extend(part for part in (output, error) if part)
        if before_branch != selected:
            rc, _, _ = await run_git(root, env, 'show-ref', '--verify', '--quiet',
                                      f'refs/heads/{selected}', timeout=15, check=False)
            if rc == 0:
                _, output, error = await run_git(root, env, 'switch', '--no-guess', '--', selected)
            else:
                # The remote may come from a single-branch clone. Use the
                # explicitly fetched ref instead of relying on Git's guessing.
                _, output, error = await run_git(root, env, 'switch', '-c', selected, remote_ref)
            logs.extend(part for part in (output, error) if part)
        _, output, error = await run_git(root, env, 'merge', '--ff-only', remote_ref)
        logs.extend(part for part in (output, error) if part)
        logs.insert(0, f'Selected branch: {selected} ({remote})')
    after = await repository_head(root, env)
    after_branch = await current_branch(root, env)
    return {'output': '\n'.join(logs), 'changed': before != after or before_branch != after_branch,
            'before': before, 'after': after, 'branch': after_branch, 'before_branch': before_branch}


def configured_extensions():
    if not EXTENSIONS_FILE.is_file():
        logger.error("[Comfy UI Additions] File extensions.txt non trovato: %s", EXTENSIONS_FILE)
        raise FileNotFoundError(f'Missing extension list: {EXTENSIONS_FILE.name}')
    names = []
    for raw_line in EXTENSIONS_FILE.read_text(encoding='utf-8').splitlines():
        name = raw_line.strip()
        if not name or name.startswith('#'):
            continue
        if name in {'.', '..'} or '/' in name or '\\' in name:
            raise ValueError(f'Invalid extension directory name: {name!r}')
        if '*' in name:
            # Treat only '*' as a wildcard; other characters remain literal.
            pattern = re.compile(re.escape(name).replace(r'\*', '.*'))
            matches = []
            for entry in sorted(CUSTOM_NODES.iterdir(), key=lambda path: path.name):
                if not pattern.fullmatch(entry.name):
                    continue
                resolved = entry.resolve()
                if resolved.parent != CUSTOM_NODES or not resolved.is_dir():
                    continue
                # Wildcards select Git extension checkouts, not loose scripts,
                # caches or unrelated directories. Git worktrees are supported.
                if not (resolved / '.git').exists():
                    continue
                matches.append(entry.name)
            if not matches:
                raise ValueError(f'No Git extension directories match {name!r}')
        else:
            matches = [name]
        for match in matches:
            if match not in names:
                names.append(match)
    if not names:
        raise ValueError(f'{EXTENSIONS_FILE.name} does not contain any extension directories')
    return names


async def pull_configured_extensions():
    results = []
    errors = []
    changed = False
    branches = configured_branches()
    for name in configured_extensions():
        extension_path = (CUSTOM_NODES / name).resolve()
        if extension_path.parent != CUSTOM_NODES or not extension_path.is_dir():
            message = 'Extension directory was not found directly inside custom_nodes'
            logger.error('[Comfy UI Additions] %s: %s', name, message)
            errors.append({'extension': name, 'error': message})
            continue
        try:
            result = await pull_repository(extension_path, branches)
            changed = changed or result['changed']
            results.append({'extension': name, **result})
        except (OSError, RuntimeError, asyncio.TimeoutError) as error:
            message = str(error) or error.__class__.__name__
            logger.error('[Comfy UI Additions] Update failed for %s: %s', name, message)
            errors.append({'extension': name, 'error': message})
    output = '\n\n'.join(
        f"[{item['extension']}]\n{item['output']}" for item in results
    )
    return {'changed': changed, 'extensions': results, 'errors': errors, 'output': output}


@PromptServer.instance.routes.post('/manga-rework/update')
async def update_extension(request):
    # Require a JSON request from the ComfyUI page, never a cross-site form.
    origin = request.headers.get('Origin')
    if (request.content_type != 'application/json'
            or request.headers.get('Sec-Fetch-Site') == 'cross-site'
            or (origin and urlsplit(origin).netloc != request.host)):
        return web.json_response({'error': 'Same-origin JSON request required'}, status=403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return web.json_response({'error': 'Invalid JSON'}, status=400)
    if payload != {}:
        return web.json_response({'error': 'This action accepts no repository or command arguments'}, status=400)
    if _lock.locked():
        return web.json_response({'error': 'An update is already running'}, status=409)
    async with _lock:
        if PromptServer.instance.prompt_queue.get_tasks_remaining():
            return web.json_response({'error': 'Wait until the ComfyUI queue is empty before updating and restarting'}, status=409)
        reboot_available = any(
            route.method == 'POST' and route.resource.canonical == '/v2/manager/reboot'
            for route in request.app.router.routes())
        if not reboot_available:
            return web.json_response({'error': 'ComfyUI-Manager restart endpoint is unavailable'}, status=503)
        try:
            result = await pull_configured_extensions()
        except FileNotFoundError as error:
            logger.error('[Comfy UI Additions] Update failed: %s', error)
            return web.json_response({'error': str(error)}, status=404)
        except ValueError as error:
            logger.error('[Comfy UI Additions] Update failed: %s', error)
            return web.json_response({'error': str(error)}, status=400)
        except OSError as error:
            logger.error('[Comfy UI Additions] Update failed: %s', error)
            return web.json_response({'error': str(error)}, status=409)
        if result['errors']:
            return web.json_response({
                **result,
                'error': 'One or more extensions could not be updated; ComfyUI will not be restarted.',
            }, status=409)
        return web.json_response({**result, 'boot_id': BOOT_ID})
