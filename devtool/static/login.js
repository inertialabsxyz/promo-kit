// The login page. The access code goes to the console's own `/login` and nowhere else; the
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
    fail(response.status === 401 ? "unknown name or wrong code" : `login failed (${response.status})`);
  } catch {
    fail("the console itself is unreachable");
  } finally {
    button.disabled = false;
  }
});
