// Confirm dialogs, result polling, copy and print buttons. Every page works without this file.
// Disable the button that was pressed while the browser moves on, so a second press cannot queue
// a second request. While a request is pending the server renders every action button disabled.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  const question = form.dataset.confirm;
  if (question && !window.confirm(question)) {
    event.preventDefault();
    return;
  }
  window.setTimeout(() => {
    form.querySelectorAll("button").forEach((button) => {
      button.disabled = true;
      button.setAttribute("data-js-disabled", "1");
    });
  }, 0);
});

// A page restored from the back-forward cache keeps the buttons the script disabled. Give those
// back, and only those: buttons the server rendered disabled belong to a pending request, whose
// state the server and the poller decide. A restored pending page is simply loaded again.
window.addEventListener("pageshow", (event) => {
  if (!event.persisted) return;
  if (document.querySelector("[data-result-url]")) {
    window.location.reload();
    return;
  }
  document.querySelectorAll("button[data-js-disabled]").forEach((button) => {
    button.disabled = false;
    button.removeAttribute("data-js-disabled");
  });
});

// While a request is pending, ask for its result every second for about a minute. When it is
// in, show it and reload once so the lists and status are fresh. If it does not arrive, or the
// answers keep failing, stop, say so and give the buttons back. Without this script the
// "Check again" link does the same by hand.
const pending = document.querySelector("[data-result-url]");
if (pending) {
  const url = pending.getAttribute("data-result-url");
  const title = pending.querySelector("strong");
  const text = pending.querySelector(".banner-text span");
  const spinner = pending.querySelector(".spinner");
  const limitMs = 60000;
  const started = Date.now();
  const giveUp = () => {
    if (spinner) spinner.hidden = true;
    if (title) title.textContent = "Still waiting";
    document.querySelectorAll("main form button[disabled]").forEach((button) => {
      button.disabled = false;
    });
  };
  const next = (delay) => {
    if (Date.now() - started + delay >= limitMs) {
      giveUp();
    } else {
      window.setTimeout(check, delay);
    }
  };
  const check = () => {
    fetch(url, {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    })
      .then((response) => {
        if (response.status === 401) {
          window.location.reload();
          throw new Error("signed out");
        }
        if (!response.ok) throw new Error("bad response");
        return response.json();
      })
      .then((data) => {
        if (data.state === "pending") {
          next(1000);
          return;
        }
        pending.className = "banner " + (data.state === "done" ? "ok" : "fail");
        if (spinner) spinner.hidden = true;
        if (title) title.textContent = data.state === "done" ? "Done!" : "That did not work";
        if (text) text.textContent = data.message;
        window.setTimeout(() => window.location.reload(), 600);
      })
      .catch(() => {
        next(2000);
      });
  };
  window.setTimeout(check, 1000);
}

// Copy and print buttons are hidden in the markup and shown only when the browser can do it.
if (navigator.clipboard && window.isSecureContext) {
  document.querySelectorAll("[data-copy]").forEach((button) => {
    const label = button.textContent;
    let timer = 0;
    const flash = (text) => {
      window.clearTimeout(timer);
      button.textContent = text;
      timer = window.setTimeout(() => {
        button.textContent = label;
      }, 1500);
    };
    button.hidden = false;
    button.addEventListener("click", () => {
      navigator.clipboard
        .writeText(button.dataset.copy || "")
        .then(() => flash("Copied!"))
        .catch(() => flash("Copy failed"));
    });
  });
}

document.querySelectorAll("[data-print]").forEach((button) => {
  button.hidden = false;
  button.addEventListener("click", () => window.print());
});
