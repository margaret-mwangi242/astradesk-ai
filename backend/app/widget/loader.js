/* AstraDesk AI website chat loader.
 * Embed: <script src="https://YOUR-ASTRADESK/widget/loader.js" data-astradesk-token="wdg_..." async></script>
 * Adds a chat bubble that opens the AstraDesk chat in an iframe served by AstraDesk.
 */
(function () {
  if (window.__astradeskWidgetLoaded) return;
  window.__astradeskWidgetLoaded = true;

  var script = document.currentScript || document.querySelector("script[data-astradesk-token]");
  if (!script) return;
  var token = script.getAttribute("data-astradesk-token");
  if (!token) { console.warn("AstraDesk: missing data-astradesk-token"); return; }
  var origin = new URL(script.src, window.location.href).origin;
  var color = script.getAttribute("data-astradesk-color") || "#4b4fd8";

  var open = false;
  var frame = document.createElement("iframe");
  frame.src = origin + "/widget/frame?token=" + encodeURIComponent(token);
  frame.title = "Chat with us";
  frame.setAttribute("allow", "");
  frame.style.cssText =
    "position:fixed;bottom:88px;right:16px;width:min(370px,calc(100vw - 32px));height:min(560px,calc(100vh - 120px));" +
    "border:0;border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.25);z-index:2147483646;display:none;background:#fff;";

  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("aria-label", "Open chat");
  button.style.cssText =
    "position:fixed;bottom:16px;right:16px;width:58px;height:58px;border-radius:50%;border:0;cursor:pointer;" +
    "background:" + color + ";color:#fff;box-shadow:0 6px 20px rgba(0,0,0,.25);z-index:2147483647;font-size:26px;line-height:58px;";
  button.textContent = "💬";

  button.addEventListener("click", function () {
    open = !open;
    frame.style.display = open ? "block" : "none";
    button.textContent = open ? "✕" : "💬";
    button.setAttribute("aria-label", open ? "Close chat" : "Open chat");
  });

  function mount() { document.body.appendChild(frame); document.body.appendChild(button); }
  if (document.body) mount(); else document.addEventListener("DOMContentLoaded", mount);
})();
