/**
 * FightAcademy — Controle acessível para mostrar/ocultar campos de senha.
 * Suporta múltiplos campos independentes, navegação por teclado, leitores de tela e mobile.
 */
document.addEventListener("DOMContentLoaded", () => {
  const ICONE_MOSTRAR =
    '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>';
  const ICONE_OCULTAR =
    '<path d="M3 3l18 18"/><path d="M10.6 10.6a2 2 0 0 0 2.8 2.8"/><path d="M9.9 5.2A11 11 0 0 1 12 5c6.5 0 10 7 10 7a16 16 0 0 1-3.1 3.9"/><path d="M6.6 6.6C3.6 8.4 2 12 2 12s3.5 7 10 7a10 10 0 0 0 3-.5"/>';

  document.querySelectorAll("[data-toggle-senha]").forEach((botao) => {
    botao.addEventListener("click", () => {
      const campoId = botao.getAttribute("aria-controls");
      const campo = campoId ? document.getElementById(campoId) : null;
      if (!campo) return;

      const visivel = campo.type === "password";
      campo.type = visivel ? "text" : "password";

      const labelMostrar = botao.getAttribute("data-label-show") || "Mostrar senha";
      const labelOcultar = botao.getAttribute("data-label-hide") || "Ocultar senha";

      botao.setAttribute("aria-pressed", String(visivel));
      botao.setAttribute("aria-label", visivel ? labelOcultar : labelMostrar);

      const icone = botao.querySelector("svg");
      if (icone) {
        icone.innerHTML = visivel ? ICONE_OCULTAR : ICONE_MOSTRAR;
      }
    });
  });
});
