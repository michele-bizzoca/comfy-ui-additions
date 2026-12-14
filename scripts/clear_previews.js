/** Clear native image-output previews at the start of a generation. */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const SETTINGS = {
    SaveImage: "ComfyUIAdditions.ClearPreviews.SaveImage",
    PreviewImage: "ComfyUIAdditions.ClearPreviews.PreviewImage",
};

app.registerExtension({
    name: "comfy-ui-additions.clear-previews",

    async setup() {
        for (const [nodeType, label] of [["SaveImage", "Save Image"], ["PreviewImage", "Preview Image"]]) {
            app.ui.settings.addSetting({
                id: SETTINGS[nodeType],
                category: ["Comfy UI Additions", "General", "Clear " + label],
                sortOrder: nodeType === "SaveImage" ? 20 : 10,
                name: "Clear " + label + " on Execution Start",
                type: "boolean",
                defaultValue: true,
                tooltip: "Clear the displayed images in " + label + " nodes when generation starts. Saved files and backend cache are not affected.",
            });
        }

        api.addEventListener("execution_start", () => {
            const enabledTypes = new Set(Object.entries(SETTINGS)
                .filter(([, id]) => app.ui.settings.getSettingValue(id))
                .map(([type]) => type));
            if (!enabledTypes.size) return;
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
                    if (enabledTypes.has(node.comfyClass ?? node.type)) {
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
