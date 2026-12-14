/** Show cumulative execution time on native image output nodes. */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const SETTINGS = {
    SaveImage: "ComfyUIAdditions.ImageTime.SaveImage",
    PreviewImage: "ComfyUIAdditions.ImageTime.PreviewImage",
};
const timings = new WeakMap();
let run = null;

function visit(graph, callback, prefix = "", ancestors = new Set()) {
    if (!graph || ancestors.has(graph)) return;
    ancestors.add(graph);
    for (const node of graph._nodes ?? []) {
        const id = prefix + String(node.id);
        callback(node, id);
        if (node.subgraph) visit(node.subgraph, callback, id + ":", ancestors);
    }
    ancestors.delete(graph);
}

function redraw() {
    app.canvas?.setDirty(true, true);
}

app.registerExtension({
    name: "comfy-ui-additions.image-execution-time",

    async setup() {
        for (const [type, label] of [["SaveImage", "Save Image"], ["PreviewImage", "Preview Image"]]) {
            app.ui.settings.addSetting({
                id: SETTINGS[type],
                category: ["Comfy UI Additions", "General", "Show Execution Time " + label],
                sortOrder: type === "SaveImage" ? 40 : 30,
                name: "Show Execution Time on " + label,
                type: "boolean",
                defaultValue: true,
                tooltip: "Show cumulative elapsed time from execution start to image output, excluding queue wait. Cached outputs are not timed.",
                onChange: redraw,
            });
        }

        api.addEventListener("execution_start", ({ detail }) => {
            const graph = app.rootGraph ?? app.graph;
            run = { id: detail?.prompt_id, start: performance.now(), graph, executing: new Set(), nodes: new Map() };
            visit(graph, (node, id) => {
                if (!Object.hasOwn(SETTINGS, node.comfyClass ?? node.type)) return;
                timings.delete(node);
                run.nodes.set(id, node);
            });
            redraw();
        });

        api.addEventListener("executing", ({ detail }) => {
            if (!run || detail?.prompt_id !== run.id || detail.node == null) return;
            run.executing.add(String(detail.node));
        });

        api.addEventListener("executed", ({ detail }) => {
            if (!run || detail?.prompt_id !== run.id || !Array.isArray(detail.output?.images) || !detail.output.images.length) return;
            // A cached UI output can also emit "executed"; only time a node
            // for which this prompt actually emitted an "executing" event.
            if (!run.executing.has(String(detail.node))) return;
            const node = run.nodes.get(String(detail.display_node ?? detail.node));
            if (!node || (app.rootGraph ?? app.graph) !== run.graph) return;
            timings.set(node, (performance.now() - run.start) / 1000);
            node.setDirtyCanvas?.(true, true);
            redraw();
        });

        for (const event of ["execution_success", "execution_error", "execution_interrupted"]) {
            api.addEventListener(event, ({ detail }) => {
                if (run && detail?.prompt_id === run.id) run = null;
            });
        }
    },

    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (!Object.hasOwn(SETTINGS, nodeData.name)) return;
        const setting = SETTINGS[nodeData.name];
        const previous = nodeType.prototype.onDrawForeground;
        nodeType.prototype.onDrawForeground = function(ctx, ...args) {
            const result = previous?.call(this, ctx, ...args);
            const seconds = timings.get(this);
            if (this.flags?.collapsed || seconds === undefined || !app.ui.settings.getSettingValue(setting)) return result;

            // Center a compact footer at the bottom of the image node.
            const width = this.size[0];
            const height = this.size[1];
            if (width < 45 || height < 24) return result;
            const label = seconds.toFixed(1) + " s";
            ctx.save();
            ctx.font = "11px sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            const badgeWidth = Math.min(width - 12, ctx.measureText(label).width + 16);
            ctx.fillStyle = "rgba(0, 0, 0, 0.72)";
            ctx.fillRect((width - badgeWidth) / 2, height - 21, badgeWidth, 17);
            ctx.fillStyle = "#fff";
            ctx.fillText(label, width / 2, height - 12.5, badgeWidth - 6);
            ctx.restore();
            return result;
        };
    },
});
