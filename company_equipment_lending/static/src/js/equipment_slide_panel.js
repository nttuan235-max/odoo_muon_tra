/** @odoo-module **/

// Handle slide-over toggle between "Tình trạng - Tồn kho" and "Chi tiết tài sản" on equipment.item form
document.addEventListener("click", (ev) => {
    const btn = ev.target.closest(".o_eq_slide_toggle_btn");
    if (!btn) {
        return;
    }
    const wrapper = btn.closest(".o_eq_slide_wrapper");
    if (wrapper) {
        wrapper.classList.toggle("o_eq_slid");
    }
});
