import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const ENDPOINT = "/comfy-ui-additions/output-preview/latest";

app.registerExtension({
    name: "comfy-ui-additions.output-preview",
    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== "LatestOutputPreview") return;
        const created = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function (...args) {
            const result = created?.apply(this, args);
            const node = this;
            // Use the LiteGraph widget layout offset, matching the gap below
            // the subfolder (4px inter-widget spacing + 5px preview margin).
            node.widgets_start_y = 12;
            const panel = document.createElement("div");
            Object.assign(panel.style, {width: "100%", height: "100%", display: "flex", flexDirection: "column", overflow: "hidden"});
            const picture = document.createElement("img");
            Object.assign(picture.style, {width: "100%", flex: "1 1 0", minHeight: "0", objectFit: "contain", display: "none"});
            const label = document.createElement("div");
            Object.assign(label.style, {fontSize: "inherit", marginTop: "6px", marginBottom: "2px", flexShrink: "0", textAlign: "center", color: "var(--input-text, #ccc)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap"});
            label.textContent = "Waiting for output…";
            panel.append(picture, label);
            node.addDOMWidget("live_output", "latest_output_preview", panel, {serialize: false, margin: 7});
            node.setSize([Math.max(node.size[0], 320), Math.max(node.size[1], 320)]);
            let busy = false, removed = false, current = "", scope = null;
            let since = 0, revision = 0;
            const folderValue = () => String(node.widgets?.find(w => w.name === "subfolder")?.value ?? "").trim();
            function clearPreview() {
                current = "";
                picture.removeAttribute("src");
                picture.style.display = "none";
                label.textContent = since ? "Waiting for new output…" : "Waiting for output…";
            }
            function executionStart(event) {
                const timestamp = Number(event.detail?.timestamp);
                since = Number.isFinite(timestamp) && timestamp > 0 ? Math.trunc(timestamp) : Date.now();
                revision++;
                clearPreview();
                void refresh();
            }
            api.addEventListener("execution_start", executionStart);
            async function refresh() {
                if (busy || removed || !node.graph) return;
                busy = true;
                let requestRevision;
                try {
                    const folder = folderValue();
                    if (folder !== scope) {
                        scope = folder;
                        revision++;
                        clearPreview();
                    }
                    requestRevision = revision;
                    const query = new URLSearchParams({subfolder: folder, since: String(since)});
                    const response = await api.fetchApi(ENDPOINT + "?" + query, {cache: "no-store"});
                    if (!response.ok) throw new Error("HTTP " + response.status);
                    const {image} = await response.json();
                    if (!image || removed || requestRevision !== revision) return;
                    const key = JSON.stringify(image);
                    if (key === current) return;
                    const url = api.apiURL("/view?" + new URLSearchParams(image));
                    const candidate = new Image();
                    candidate.src = url;
                    await candidate.decode();
                    if (removed || requestRevision !== revision || folder !== folderValue()) return;
                    picture.src = url;
                    picture.style.display = "block";
                    label.textContent = [image.subfolder, image.filename].filter(Boolean).join("/");
                    current = key;
                } catch (err) {
                    if (!current && !removed && requestRevision === revision) label.textContent = "Waiting for readable output…";
                } finally {
                    busy = false;
                }
            }
            const timer = setInterval(refresh, 500);
            const previousRemoved = node.onRemoved;
            node.onRemoved = function (...args) {
                removed = true;
                clearInterval(timer);
                api.removeEventListener("execution_start", executionStart);
                return previousRemoved?.apply(this, args);
            };
            return result;
        };
    }
});
