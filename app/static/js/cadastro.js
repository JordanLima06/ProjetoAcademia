/**
 * FightAcademy — Validações e Interações da Página de Cadastro
 */
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("cadastro-form");
  if (!form) return;

  const nome = document.getElementById("nome");
  const email = document.getElementById("email");
  const telefone = document.getElementById("telefone");
  const dataNascimento = document.getElementById("data_nascimento");
  const plano = document.getElementById("plano");
  const senha = document.getElementById("senha");
  const confirmar = document.getElementById("confirmar");
  const modalidade = document.getElementById("modalidade");

  const campos = [
    nome,
    email,
    telefone,
    dataNascimento,
    plano,
    senha,
    confirmar,
    modalidade
  ].filter(Boolean);

  const statusCadastro = document.getElementById("cadastro-status");
  const modalidadeInfo = document.getElementById("modalidade-info");
  const modalidadeErro = document.getElementById("modalidade-erro");
  const botaoGoogle = document.getElementById("google");
  const statusGoogle = document.getElementById("google-status");

  /* -----------------------------------------------------------
     1. Modalidades dinâmicas conforme o plano selecionado (API)
  ----------------------------------------------------------- */
  const urlParams = new URLSearchParams(window.location.search);
  const planoParam = urlParams.get("plano");
  let abortModalidades = null;

  function definirEstadoModalidadeSemPlano() {
    if (!modalidade) return;
    modalidade.innerHTML = "";
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Selecione primeiro um plano";
    opt.disabled = true;
    opt.selected = true;
    modalidade.appendChild(opt);
    modalidade.value = "";
    modalidade.disabled = true;
    modalidade.required = false;
    modalidade.dataset.serverRendered = "false";
    modalidade.dataset.renderedPlan = "";
    modalidade.setAttribute("aria-invalid", "false");
    if (modalidadeErro) modalidadeErro.textContent = "";
    if (modalidadeInfo) {
      modalidadeInfo.textContent = "Escolha um plano acima para visualizar as modalidades incluídas.";
    }
  }

  async function carregarModalidadesPorPlano(
    planoSlug,
    preferenciaAnterior = "",
    { anunciarDesmarcacao = true } = {}
  ) {
    if (!modalidade) return;

    const slugLimpo = (planoSlug || "").trim();
    if (!slugLimpo) {
      definirEstadoModalidadeSemPlano();
      return;
    }

    const templateUrl = modalidade.dataset.modalidadesUrlTemplate || "/api/planos/__PLANO__/modalidades";
    const endpoint = templateUrl.replace("__PLANO__", encodeURIComponent(slugLimpo));

    if (abortModalidades) {
      abortModalidades.abort();
    }
    abortModalidades = new AbortController();

    modalidade.disabled = true;
    modalidade.setAttribute("aria-busy", "true");
    if (modalidadeInfo) {
      modalidadeInfo.textContent = "Carregando modalidades disponíveis para o plano selecionado...";
    }

    try {
      const resposta = await fetch(endpoint, {
        method: "GET",
        headers: { Accept: "application/json" },
        credentials: "same-origin",
        signal: abortModalidades.signal
      });

      if (!resposta.ok) {
        throw new Error(`HTTP ${resposta.status}`);
      }

      const dados = await resposta.json();
      const lista = Array.isArray(dados.modalidades) ? dados.modalidades : [];

      modalidade.innerHTML = "";
      modalidade.dataset.serverRendered = "true";
      modalidade.dataset.renderedPlan = slugLimpo;

      if (lista.length === 0) {
        const optVazia = document.createElement("option");
        optVazia.value = "";
        optVazia.textContent = "Nenhuma modalidade disponível para este plano";
        optVazia.disabled = true;
        optVazia.selected = true;
        modalidade.appendChild(optVazia);
        modalidade.value = "";
        modalidade.disabled = true;
        modalidade.required = false;
        modalidade.setAttribute("aria-invalid", "false");
        if (modalidadeErro) modalidadeErro.textContent = "";
        if (modalidadeInfo) {
          modalidadeInfo.textContent = "Este plano não possui modalidades disponíveis no momento.";
        }
        return;
      }

      const optPlaceholder = document.createElement("option");
      optPlaceholder.value = "";
      optPlaceholder.textContent = "Selecione uma modalidade";
      optPlaceholder.disabled = true;
      modalidade.appendChild(optPlaceholder);

      let manteveSelecao = false;
      lista.forEach((item) => {
        const opt = document.createElement("option");
        opt.value = item.slug;
        opt.textContent = item.tag ? `${item.nome} (${item.tag})` : item.nome;
        if (preferenciaAnterior && item.slug === preferenciaAnterior) {
          opt.selected = true;
          manteveSelecao = true;
        }
        modalidade.appendChild(opt);
      });

      if (manteveSelecao) {
        modalidade.value = preferenciaAnterior;
      } else {
        optPlaceholder.selected = true;
        modalidade.value = "";
      }

      modalidade.disabled = false;
      modalidade.required = true;
      modalidade.setAttribute("aria-invalid", "false");
      if (modalidadeErro) modalidadeErro.textContent = "";

      if (modalidadeInfo) {
        if (anunciarDesmarcacao && preferenciaAnterior && !manteveSelecao) {
          modalidadeInfo.textContent =
            "A modalidade selecionada anteriormente não faz parte deste plano e foi desmarcada.";
        } else {
          modalidadeInfo.textContent = "";
        }
      }
    } catch (erro) {
      if (erro && erro.name === "AbortError") return;
      modalidade.innerHTML = "";
      const optErro = document.createElement("option");
      optErro.value = "";
      optErro.textContent = "Não foi possível carregar as modalidades";
      optErro.disabled = true;
      optErro.selected = true;
      modalidade.appendChild(optErro);
      modalidade.value = "";
      modalidade.disabled = true;
      modalidade.required = false;
      modalidade.dataset.serverRendered = "false";
      modalidade.dataset.renderedPlan = "";
      if (modalidadeInfo) {
        modalidadeInfo.textContent = "Erro ao consultar modalidades do plano. Tente selecionar o plano novamente.";
      }
    } finally {
      modalidade.removeAttribute("aria-busy");
    }
  }

  // Pré-seleção de plano via URL somente se o servidor não tiver definido outro valor
  if (planoParam && plano && !plano.value) {
    const optPlano = plano.querySelector(`option[value="${CSS.escape(planoParam)}"]`);
    if (optPlano) {
      plano.value = planoParam;
    }
  }

  if (plano && modalidade) {
    plano.addEventListener("change", () => {
      const selecaoAnterior = modalidade.value || "";
      carregarModalidadesPorPlano(plano.value, selecaoAnterior, { anunciarDesmarcacao: true });
    });

    const planoAtual = (plano.value || "").trim();
    const jaRenderizadoNoServidor =
      modalidade.dataset.serverRendered === "true" &&
      (modalidade.dataset.renderedPlan || "").trim() === planoAtual;

    const selecaoInicialServidor = (modalidade.value || modalidade.dataset.initialValue || "").trim();
    modalidade.dataset.initialValue = "";

    if (!planoAtual) {
      if (!modalidade.disabled) {
        definirEstadoModalidadeSemPlano();
      }
    } else if (!jaRenderizadoNoServidor) {
      // Carrega via API somente se o estado atual do select não tiver sido renderizado pelo servidor
      carregarModalidadesPorPlano(planoAtual, selecaoInicialServidor, { anunciarDesmarcacao: false });
    }
  }

  /* -----------------------------------------------------------
     2. Máscara de Telefone: (XX) XXXXX-XXXX
  ----------------------------------------------------------- */
  if (telefone) {
    telefone.addEventListener("input", (e) => {
      let valor = e.target.value.replace(/\D/g, "");
      if (valor.length > 11) valor = valor.slice(0, 11);

      if (valor.length > 10) {
        valor = valor.replace(/^(\d{2})(\d{5})(\d{4})$/, "($1) $2-$3");
      } else if (valor.length > 6) {
        valor = valor.replace(/^(\d{2})(\d{4})(\d{0,4})$/, "($1) $2-$3");
      } else if (valor.length > 2) {
        valor = valor.replace(/^(\d{2})(\d{0,5})$/, "($1) $2");
      } else if (valor.length > 0) {
        valor = valor.replace(/^(\d*)$/, "($1");
      }

      e.target.value = valor;
    });
  }

  /* -----------------------------------------------------------
     3. Regras de Validação de Campos
  ----------------------------------------------------------- */
  function validar(campo) {
    if (!campo) return false;

    if (campo === modalidade && (campo.disabled || !campo.required)) {
      campo.setAttribute("aria-invalid", "false");
      if (modalidadeErro) modalidadeErro.textContent = "";
      return true;
    }

    let erro = "";
    const valor = campo.value.trim();

    if (!valor) {
      erro = "Preencha este campo.";
    } else if (campo === nome && valor.length < 2) {
      erro = "Informe seu nome completo.";
    } else if (campo === email && (campo.validity.typeMismatch || !/^[\w\.-]+@[\w\.-]+\.\w+$/.test(valor))) {
      erro = "Informe um e-mail válido.";
    } else if (campo === telefone) {
      const digitos = valor.replace(/\D/g, "");
      if (digitos.length < 10) {
        erro = "Informe um telefone válido com DDD.";
      }
    } else if (campo === dataNascimento) {
      const data = new Date(valor);
      const ano = data.getFullYear();
      const anoAtual = new Date().getFullYear();
      if (isNaN(data.getTime()) || ano < 1900 || ano > anoAtual) {
        erro = "Informe uma data de nascimento válida.";
      }
    } else if (campo === plano && !valor) {
      erro = "Selecione um plano.";
    } else if (campo === modalidade && !valor) {
      erro = "Selecione uma modalidade.";
    } else if (campo === senha && valor.length < 8) {
      erro = "A senha precisa ter pelo menos 8 caracteres.";
    } else if (campo === confirmar && valor !== senha.value) {
      erro = "As senhas não são iguais.";
    }

    campo.setAttribute("aria-invalid", String(Boolean(erro)));

    // Elemento para renderizar mensagem de erro associada
    const idMensagem = `${campo.id.replace("_", "-")}-erro`;
    const mensagemErro = document.getElementById(idMensagem) || document.getElementById(`${campo.id}-erro`);
    if (mensagemErro) {
      mensagemErro.textContent = erro;
    }

    return erro === "";
  }

  // Validação em tempo real ao interagir
  campos.forEach((campo) => {
    const eventoTipo = campo.tagName === "SELECT" ? "change" : "input";

    campo.addEventListener(eventoTipo, () => {
      if (statusCadastro) statusCadastro.textContent = "";

      if (campo.getAttribute("aria-invalid") === "true") {
        validar(campo);
      }

      if (campo === senha && confirmar && confirmar.value) {
        validar(confirmar);
      }
      if (campo === confirmar && confirmar.value) {
        validar(confirmar);
      }
    });

    campo.addEventListener("blur", () => {
      if (campo.value.trim()) {
        validar(campo);
      }
    });
  });

  /* -----------------------------------------------------------
     4. Mostrar e Ocultar Senha (Acessível via aria-controls)
  ----------------------------------------------------------- */
  document.querySelectorAll(".toggle-senha").forEach((botao) => {
    botao.addEventListener("click", () => {
      const campoId = botao.getAttribute("aria-controls");
      const campo = document.getElementById(campoId);

      if (!campo) return;

      const mostrar = campo.type === "password";
      campo.type = mostrar ? "text" : "password";

      botao.setAttribute("aria-pressed", String(mostrar));
      botao.setAttribute("aria-label", mostrar ? "Ocultar senha" : "Mostrar senha");
      botao.textContent = mostrar ? "Ocultar" : "Mostrar";
    });
  });

  /* -----------------------------------------------------------
     5. Envio do Formulário (Validação Completa)
  ----------------------------------------------------------- */
  form.addEventListener("submit", (evento) => {
    const resultados = campos.map(validar);
    const primeiroErro = resultados.indexOf(false);

    if (primeiroErro !== -1) {
      evento.preventDefault();
      if (statusCadastro) {
        statusCadastro.textContent = "Existem campos que precisam ser corrigidos.";
      }
      campos[primeiroErro].focus();
      return;
    }

    // Formulário validado com sucesso: prossegue com a submissão para o Flask
  });

  /* -----------------------------------------------------------
     6. Botão Google Demonstrativo
  ----------------------------------------------------------- */
  if (botaoGoogle && statusGoogle) {
    botaoGoogle.addEventListener("click", () => {
      statusGoogle.textContent = "O cadastro com Google ainda não está conectado.";
    });
  }
});
