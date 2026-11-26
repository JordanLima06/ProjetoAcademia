/**
 * FightAcademy — Interações e validações acessíveis da página de redefinição de senha
 */
document.addEventListener("DOMContentLoaded", () => {
  // Alternância acessível para mostrar/ocultar senha
  document.querySelectorAll("[data-toggle-senha]").forEach((botao) => {
    botao.addEventListener("click", () => {
      const campoId = botao.getAttribute("aria-controls");
      const campo = campoId ? document.getElementById(campoId) : null;
      if (!campo) return;

      const visivel = campo.type === "password";
      campo.type = visivel ? "text" : "password";

      botao.setAttribute("aria-pressed", String(visivel));
      botao.setAttribute("aria-label", visivel ? "Ocultar senha" : "Mostrar senha");

      const icone = botao.querySelector("svg");
      if (icone) {
        icone.innerHTML = visivel
          ? '<path d="M3 3l18 18"/><path d="M10.6 10.6a2 2 0 0 0 2.8 2.8"/><path d="M9.9 5.2A11 11 0 0 1 12 5c6.5 0 10 7 10 7a16 16 0 0 1-3.1 3.9"/><path d="M6.6 6.6C3.6 8.4 2 12 2 12s3.5 7 10 7a10 10 0 0 0 3-.5"/>'
          : '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>';
      }
    });
  });

  // Validação do formulário de redefinição
  const formRedefinir = document.getElementById("redefinir-form");
  if (formRedefinir) {
    const senha = document.getElementById("senha");
    const confirmar = document.getElementById("confirmar");
    const status = document.getElementById("redefinir-status");

    formRedefinir.noValidate = true;

    function validarCampo(campo, erroId) {
      if (!campo) return false;
      let mensagem = "";

      if (!campo.value) {
        mensagem = "Preencha este campo.";
      } else if (campo === senha && campo.value.length < 8) {
        mensagem = "A nova senha deve ter pelo menos 8 caracteres.";
      } else if (campo === confirmar && senha && campo.value !== senha.value) {
        mensagem = "A confirmação de senha não coincide.";
      }

      const erro = document.getElementById(erroId);
      if (erro) erro.textContent = mensagem;
      campo.setAttribute("aria-invalid", String(Boolean(mensagem)));
      return mensagem === "";
    }

    formRedefinir.addEventListener("submit", (evento) => {
      const senhaOk = validarCampo(senha, "senha-erro");
      const confirmarOk = validarCampo(confirmar, "confirmar-erro");

      if (!senhaOk || !confirmarOk) {
        evento.preventDefault();
        if (status) {
          status.textContent = "Confira os campos indicados antes de continuar.";
        }
        (!senhaOk ? senha : confirmar)?.focus();
      }
    });

    senha?.addEventListener("input", () => {
      if (senha.getAttribute("aria-invalid") === "true") {
        validarCampo(senha, "senha-erro");
      }
      if (confirmar && confirmar.value) {
        validarCampo(confirmar, "confirmar-erro");
      }
      if (status) status.textContent = "";
    });

    confirmar?.addEventListener("input", () => {
      if (confirmar.getAttribute("aria-invalid") === "true" || confirmar.value) {
        validarCampo(confirmar, "confirmar-erro");
      }
      if (status) status.textContent = "";
    });
  }

  // Validação do formulário auxiliar de nova solicitação de recuperação
  const recuperarForm = document.getElementById("recuperar-form");
  const recuperarEmail = document.getElementById("recuperar-email");
  if (recuperarForm && recuperarEmail) {
    recuperarForm.noValidate = true;

    function validarEmail() {
      let mensagem = "";
      if (!recuperarEmail.value.trim()) {
        mensagem = "Preencha este campo.";
      } else if (recuperarEmail.validity.typeMismatch) {
        mensagem = "Informe um e-mail válido.";
      }
      const erro = document.getElementById("recuperar-erro");
      if (erro) erro.textContent = mensagem;
      recuperarEmail.setAttribute("aria-invalid", String(Boolean(mensagem)));
      return mensagem === "";
    }

    recuperarForm.addEventListener("submit", (evento) => {
      if (!validarEmail()) {
        evento.preventDefault();
        recuperarEmail.focus();
      }
    });

    recuperarEmail.addEventListener("input", () => {
      if (recuperarEmail.getAttribute("aria-invalid") === "true") {
        validarEmail();
      }
    });
  }
});
