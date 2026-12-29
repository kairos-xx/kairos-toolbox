/** Secure, dependency-free operator dashboard. */
(() => {
  let token = "";
  let tab = "machines";
  let cursor = 0;
  let generation = 0;
  /**
   * Find a required dashboard element.
   * @param {string} id - DOM identifier.
   * @returns {HTMLElement} Matching element.
   * @throws {Error} When the element is missing.
   */
  const element = id => {
    const found = document.getElementById(id);
    if (found === null) throw new Error(`Missing dashboard element: ${id}`);
    return found;
  };
  /**
   * Find and verify a form input or selector.
   * @param {string} id - Form field identifier.
   * @returns {HTMLInputElement | HTMLSelectElement} Matching field.
   * @throws {Error} When the field is missing.
   * @throws {TypeError} When the element is not a valid form field.
   */
  const field = id => {
    const found = element(id);
    if (!(found instanceof HTMLInputElement) && !(found instanceof HTMLSelectElement))
      throw new TypeError(`Dashboard field is not an input: ${id}`);
    return found;
  };
  /**
   * Display the latest operational status.
   * @param {string} message - Status description.
   * @param {boolean} [error] - Whether this indicates an error.
   * @returns {void}
   */
  const info = (message, error = false) => {
    const target = element("message");
    target.textContent = message;
    target.className = error ? "error" : "ok";
  };
  /**
   * Make an authenticated same-origin API request.
   * @param {string} path - API route.
   * @param {RequestInit} [options] - Additional fetch options.
   * @returns {Promise<Response>} Successful HTTP response.
   * @throws {Error} When authentication is missing or the request fails.
   */
  const request = async (path, options = {}) => {
    if (!token) throw new Error("Authenticate first");
    const headers = new Headers(options.headers);
    headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(path, {...options, headers, cache: "no-store"});
    if (!response.ok)
      throw new Error(`HTTP ${response.status}: ${(await response.text()).slice(0, 200)}`);
    return response;
  };
  /**
   * Monotonically advance the event cursor after a verified response.
   * @param {number} next - Next acknowledged event ID.
   * @returns {void}
   */
  const advanceCursor = next => {
    if (next >= cursor) cursor = next;
  };
  /**
   * Render the currently selected dashboard view without stale responses.
   * @returns {Promise<void>} Completion of the refresh.
   */
  const refresh = async () => {
    const sequence = ++generation;
    const selected = tab;
    const since = cursor;
    try {
      const response = await request(
        selected === "events" ? `/v2/events?after=${since}` : `/v2/${selected}`,
      );
      const data = selected === "metrics" ? await response.text() : await response.json();
      if (sequence !== generation) return;
      element("results").textContent = typeof data === "string" ? data : JSON.stringify(data, null, 2);
      if (selected === "events" && data !== null && typeof data === "object" && "events" in data && Array.isArray(data.events)) {
        const last = data.events.at(-1);
        if (last !== null && typeof last === "object" && typeof last.id === "number" && Number.isSafeInteger(last.id) && last.id >= since) advanceCursor(last.id);
      }
      info("Connected");
    } catch (caught) {
      if (sequence === generation)
        info(caught instanceof Error ? caught.message : String(caught), true);
    }
  };
  element("auth").addEventListener("submit", event => {
    event.preventDefault();
    token = field("token").value;
    field("token").value = "";
    refresh().catch(error => info(String(error), true));
  });
  element("signout").addEventListener("click", () => {
    generation += 1;
    token = "";
    cursor = 0;
    element("results").textContent = "Signed out";
    info("Token discarded");
  });
  document.querySelectorAll("[data-tab]").forEach(button => {
    if (!(button instanceof HTMLElement)) return;
    button.addEventListener("click", () => {
      const selected = button.getAttribute("data-tab");
      if (typeof selected === "string" && /^[a-z][a-z0-9_-]{0,40}$/.test(selected)) {
        tab = selected;
        cursor = 0;
        element("section-title").textContent = button.textContent;
        refresh().catch(error => info(String(error), true));
      }
    });
  });
  element("refresh").addEventListener("click", () => {
    refresh().catch(error => info(String(error), true));
  });
  element("command").addEventListener("submit", async event => {
    event.preventDefault();
    try {
      const action = field("operation").value;
      const response = await request("/v2/commands", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          machine: field("machine").value,
          action,
          service: action === "restart" ? field("service").value : "",
        }),
      });
      info(`Queued command ${JSON.stringify(await response.json())}`);
    } catch (caught) {
      info(caught instanceof Error ? caught.message : String(caught), true);
    }
  });
})();
