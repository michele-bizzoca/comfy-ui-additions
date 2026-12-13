/** Clear native image-output previews at the start of a generation. */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const SETTING_ID = "ComfyUIAdditions.ClearPreviews.Enabled";
const NODE_TYPES = new Set(["SaveImage", "PreviewImage"]);

app.registerExtension({
    name: "comfy-ui-additions.clear-previews",

    async setup() {
        app.ui.settings.addSetting({
            id: SETTING_ID,
            category: ["Comfy UI Additions"],
            name: "Clear Image Previews on Execution Start",
            type: "boolean",
            defaultValue: true,
            tooltip: "Clear the displayed images in native Save Image and Preview Image nodes when generation starts. Saved files and backend cache are not affected.",
        });

        api.addEventListener("execution_start", () => {
            if (!app.ui.settings.getSettingValue(SETTING_ID)) return;
            const graph = app.rootGraph ?? app.graph;
            if (!graph) return;

            // Keep unrelated output metadata intact. Assign a new object so
            // newer frontends also synchronize their reactive output store.
            const outputs = { ...app.nodeOutputs };
            let changed = false;
            const clearGraph = (currentGraph, prefix = "", visited = new Set()) => {
                if (!currentGraph || visited.has(currentGraph)) return;
                visited.add(currentGraph);
                for (const node of currentGraph._nodes ?? []) {
                    const id = prefix + String(node.id);
                    if (NODE_TYPES.has(node.comfyClass ?? node.type)) {
                        if (Object.prototype.hasOwnProperty.call(outputs, id)) {
                            delete outputs[id];
                            changed = true;
                        }
                        node.imgs = [];
                        node.images = [];
                        node.imageIndex = null;
                        if (app.nodePreviewImages) delete app.nodePreviewImages[id];
                        node.setDirtyCanvas?.(true, true);
                    }
                    if (node.subgraph) clearGraph(node.subgraph, id + ":", visited);
                }
                visited.delete(currentGraph);
            };

            clearGraph(graph);
            if (changed) app.nodeOutputs = outputs;
            app.canvas?.setDirty(true, true);
        });
    },
});
