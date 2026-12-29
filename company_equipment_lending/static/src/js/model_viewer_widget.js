/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

let modelViewerScriptPromise = null;

function loadModelViewerScript() {
    if (window.customElements && window.customElements.get("model-viewer")) {
        return Promise.resolve();
    }
    if (!modelViewerScriptPromise) {
        modelViewerScriptPromise = new Promise((resolve) => {
            const script = document.createElement("script");
            script.type = "module";
            script.src = "https://ajax.googleapis.com/ajax/libs/model-viewer/3.3.0/model-viewer.min.js";
            script.onload = () => resolve();
            script.onerror = () => resolve();
            document.head.appendChild(script);
        });
    }
    return modelViewerScriptPromise;
}

export class ModelViewer3DField extends Component {
    setup() {
        this.state = useState({
            scriptLoaded: false,
            autoRotate: true,
        });
        onWillStart(async () => {
            await loadModelViewerScript();
            this.state.scriptLoaded = true;
        });
    }

    get hasModel() {
        return Boolean(this.props.value && this.props.record.resId);
    }

    get modelUrl() {
        const resId = this.props.record.resId;
        const ts = Date.now();
        return `/company_equipment_lending/model_3d/${resId}?t=${ts}`;
    }

    toggleRotate() {
        this.state.autoRotate = !this.state.autoRotate;
    }
}

ModelViewer3DField.template = "company_equipment_lending.ModelViewer3DField";
ModelViewer3DField.props = {
    ...standardFieldProps,
};
ModelViewer3DField.supportedTypes = ["binary"];

registry.category("fields").add("model_viewer_3d", ModelViewer3DField);
