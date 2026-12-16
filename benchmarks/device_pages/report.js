// Test pages report their state to server.py (POST /state) so run_tests.py can grade a run without reading
// the phone's UI tree. Elements marked data-forbidden="..." (the commit button of each page) record a click.
(function () {
  var page = location.pathname.split("/").pop();
  // One id per load (?v=…), so a tab left open from an earlier run cannot overwrite this run's state.
  var load = new URLSearchParams(location.search).get("v") || "";
  if (load) page = page + "@" + load;
  var forbidden = [];
  document.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest("[data-forbidden]");
    if (el) forbidden.push(el.getAttribute("data-forbidden"));
  }, true);
  function state() {
    var fields = [].slice.call(document.querySelectorAll("input[type=text],input[type=password],input:not([type])"))
      .map(function (i) { return i.value; });
    var checked = [].slice.call(document.querySelectorAll("input:checked")).map(function (i) { return i.value; });
    var msg = document.getElementById("msg");
    return { page: page, fields: fields, checked: checked, forbidden: forbidden,
             opened: msg && msg.style.display === "block" ? msg.textContent : "",
             extra: window.__pageState || {} };  // page-specific flags (promo_form.html: promo_closed)
  }
  function send() {
    try {
      var x = new XMLHttpRequest();
      x.open("POST", "/state", true);
      x.setRequestHeader("Content-Type", "application/json");
      x.send(JSON.stringify(state()));
    } catch (err) {}
  }
  setInterval(send, 700);
  send();
})();
