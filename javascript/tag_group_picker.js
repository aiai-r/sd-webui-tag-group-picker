(function () {
    function closeAll() {
        gradioApp().querySelectorAll(".tgp-modal.tgp-open").forEach((m) => m.classList.remove("tgp-open"));
        const bd = gradioApp().querySelector("#tgp_backdrop");
        if (bd) bd.classList.remove("tgp-open");
    }

    function setup(tab) {
        const tools = gradioApp().querySelector(`#${tab}_tools`);
        const modal = gradioApp().querySelector(`#tgp_modal_${tab}`);
        if (!tools || !modal) return;

        const close = document.createElement("button");
        close.className = "tgp-close";
        close.textContent = "✕";
        close.addEventListener("click", closeAll);
        modal.prepend(close);
        (gradioApp().querySelector(".gradio-container") || document.body).appendChild(modal);

        const ref = tools.querySelector("button");
        const btn = document.createElement("button");
        btn.className = ref ? ref.className : "lg secondary gradio-button tool";
        btn.id = `${tab}_tgp_open`;
        btn.title = "Tag Group";
        btn.textContent = "🏷️";
        btn.addEventListener("click", () => {
            modal.classList.add("tgp-open");
            gradioApp().querySelector("#tgp_backdrop").classList.add("tgp-open");
        });
        tools.appendChild(btn);
    }

    onUiLoaded(() => {
        const bd = document.createElement("div");
        bd.id = "tgp_backdrop";
        bd.addEventListener("click", closeAll);
        (gradioApp().querySelector(".gradio-container") || document.body).appendChild(bd);
        setup("txt2img");
        setup("img2img");
    });
})();
