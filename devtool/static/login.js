// The page "Sign in". The access code goes to the console's own `/login` and nowhere else; the
// session it earns is an HttpOnly cookie this script never sees.

const form = document.getElementById("login-form");
const error = document.getElementById("login-error");
const button = document.getElementById("login");

function fail(message) {
  error.textContent = message;
  error.hidden = false;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.hidden = true;
  button.disabled = true;
  try {
    const response = await fetch("/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: document.getElementById("name").value.trim(),
        code: document.getElementById("code").value,
      }),
    });
    if (response.ok) {
      window.location.assign("/");
      return;
    }
    fail(
      response.status === 401
        ? "The name or the access code is not correct. Examine them, then try again."
        : `The console could not sign you in (error ${response.status}). Try again in a minute.`,
    );
  } catch {
    fail("The console did not answer. Try again in a minute.");
  } finally {
    button.disabled = false;
  }
});
