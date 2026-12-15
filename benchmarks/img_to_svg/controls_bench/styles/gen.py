"""Pages showing radio / checkbox / switch drawn by real CSS kits and common custom styles. Truth from the markup."""
import json, os, html
D = os.path.dirname(os.path.abspath(__file__))
RADIOS = [("Size S", 0, 0), ("Size M", 1, 0), ("Size L", 0, 0), ("Size XL", 0, 1)]
CHECKS = [("Trân châu đen", 1, 0), ("Thạch dừa", 0, 0), ("Pudding trứng", 1, 0), ("Kem cheese", 0, 0), ("Hạt sen", 0, 1)]
SWITCH = [("Thông báo đơn hàng", 1, 0), ("Chế độ tiết kiệm", 0, 0)]

def a(c, d):
    return (" checked" if c else "") + (" disabled" if d else "")

KITS = {
 "bootstrap": dict(css="bootstrap.css", body="",
   radio=lambda l, c, d, i: f'<div class="form-check my-3"><input class="form-check-input" type="radio" name="r" id="r{i}"{a(c,d)}><label class="form-check-label" for="r{i}">{l}</label></div>',
   check=lambda l, c, d, i: f'<div class="form-check my-3"><input class="form-check-input" type="checkbox" id="c{i}"{a(c,d)}><label class="form-check-label" for="c{i}">{l}</label></div>',
   switch=lambda l, c, d, i: f'<div class="form-check form-switch my-3"><input class="form-check-input" type="checkbox" role="switch" id="s{i}"{a(c,d)}><label class="form-check-label" for="s{i}">{l}</label></div>'),
 "pico": dict(css="pico.css", body="",
   radio=lambda l, c, d, i: f'<label><input type="radio" name="r"{a(c,d)}> {l}</label>',
   check=lambda l, c, d, i: f'<label><input type="checkbox"{a(c,d)}> {l}</label>',
   switch=lambda l, c, d, i: f'<label><input type="checkbox" role="switch"{a(c,d)}> {l}</label>'),
 "materialize": dict(css="materialize.css", body="",
   radio=lambda l, c, d, i: f'<p><label><input name="r" type="radio"{a(c,d)}/><span>{l}</span></label></p>',
   check=lambda l, c, d, i: f'<p><label><input type="checkbox" class="filled-in"{a(c,d)}/><span>{l}</span></label></p>',
   switch=lambda l, c, d, i: f'<div class="switch" style="margin:14px 0"><label>{l} <input type="checkbox"{a(c,d)}><span class="lever"></span></label></div>'),
 "spectre": dict(css="spectre.css", body="",
   radio=lambda l, c, d, i: f'<label class="form-radio"><input type="radio" name="r"{a(c,d)}><i class="form-icon"></i> {l}</label>',
   check=lambda l, c, d, i: f'<label class="form-checkbox"><input type="checkbox"{a(c,d)}><i class="form-icon"></i> {l}</label>',
   switch=lambda l, c, d, i: f'<label class="form-switch"><input type="checkbox"{a(c,d)}><i class="form-icon"></i> {l}</label>'),
 "bulma_native": dict(css="bulma.css", body="",
   radio=lambda l, c, d, i: f'<div class="my-3"><label class="radio"><input type="radio" name="r"{a(c,d)}> {l}</label></div>',
   check=lambda l, c, d, i: f'<div class="my-3"><label class="checkbox"><input type="checkbox"{a(c,d)}> {l}</label></div>',
   switch=None),
}
CUSTOM_BASE = """body{font:17px system-ui,sans-serif;margin:0;padding:12px 18px;background:BG;color:FG}
h3{font-size:18px;margin:22px 0 6px}.row{display:flex;align-items:center;gap:14px;padding:12px 0;border-bottom:1px solid LINE}
.row.dis{color:DIS}input{appearance:none;-webkit-appearance:none;margin:0;flex:none}
.right{justify-content:space-between}"""
CUSTOM = {
 # selection only changes the border colour/width, inside stays empty
 "border_only": dict(vars=dict(BG="#fff", FG="#222", LINE="#eee", DIS="#bbb"), css="""
   input{width:22px;height:22px;border:2px solid #9e9e9e;background:#fff}
   input[type=radio]{border-radius:50%} input[type=checkbox]{border-radius:4px}
   input:checked{border:4px solid #e53935} input:disabled{border-color:#ddd;background:#f3f3f3}"""),
 # checked radio is a full disc (no ring gap), checked box filled with a white tick
 "filled": dict(vars=dict(BG="#fff", FG="#222", LINE="#eee", DIS="#bbb"), css="""
   input{width:22px;height:22px;border:2px solid #757575;background:#fff;display:grid;place-content:center}
   input[type=radio]{border-radius:50%} input[type=radio]:checked{background:#1e88e5;border-color:#1e88e5}
   input[type=checkbox]{border-radius:3px} input[type=checkbox]:checked{background:#ee4d2d;border-color:#ee4d2d}
   input[type=checkbox]:checked::after{content:"";width:6px;height:12px;border:solid #fff;border-width:0 3px 3px 0;transform:rotate(45deg) translate(-1px,-2px)}
   input:disabled{border-color:#ccc;background:#f0f0f0}"""),
 # iOS-like round checkboxes, control on the right of the row
 "ios_round_right": dict(vars=dict(BG="#f2f2f7", FG="#000", LINE="#d1d1d6", DIS="#c7c7cc"), right=True, css="""
   .row{background:#fff;padding:12px 14px;margin:0 -6px} input{width:24px;height:24px;border-radius:50%;border:2px solid #c7c7cc;display:grid;place-content:center}
   input:checked{background:#007aff;border-color:#007aff} input:checked::after{content:"";width:6px;height:11px;border:solid #fff;border-width:0 2.5px 2.5px 0;transform:rotate(45deg) translate(-1px,-1px)}
   input:disabled{opacity:.4}"""),
 # dark theme, teal accent
 "dark": dict(vars=dict(BG="#121212", FG="#e8e8e8", LINE="#2a2a2a", DIS="#5a5a5a"), css="""
   input{width:20px;height:20px;border:2px solid #9aa0a6;background:transparent;display:grid;place-content:center}
   input[type=radio]{border-radius:50%} input[type=radio]:checked{border-color:#4db6ac}
   input[type=radio]:checked::after{content:"";width:10px;height:10px;border-radius:50%;background:#4db6ac}
   input[type=checkbox]{border-radius:2px} input[type=checkbox]:checked{background:#4db6ac;border-color:#4db6ac}
   input[type=checkbox]:checked::after{content:"";width:5px;height:10px;border:solid #121212;border-width:0 2.5px 2.5px 0;transform:rotate(45deg) translate(-1px,-1px)}
   input:disabled{border-color:#444}"""),
 # big square check tiles with rounded corners (food apps), green accent
 "rounded_green": dict(vars=dict(BG="#fff", FG="#1c1c1c", LINE="#f0f0f0", DIS="#b0b0b0"), css="""
   input{width:26px;height:26px;border:2px solid #cfcfcf;border-radius:8px;display:grid;place-content:center}
   input:checked{background:#00b14f;border-color:#00b14f}
   input[type=radio]:checked::after{content:"";width:10px;height:10px;border-radius:50%;background:#fff}
   input[type=checkbox]:checked::after{content:"";width:6px;height:12px;border:solid #fff;border-width:0 3px 3px 0;transform:rotate(45deg) translate(-1px,-2px)}
   input:disabled{background:#f2f2f2;border-color:#e3e3e3}"""),
}

def page(name):
    truth = []
    if name in KITS:
        k = KITS[name]
        head = f'<link rel="stylesheet" href="../css/{k["css"]}"><style>body{{padding:12px 18px;font-size:17px}}</style>'
        parts = ["<h5>Kích cỡ *</h5>"] + [k["radio"](l, c, d, i) for i, (l, c, d) in enumerate(RADIOS)]
        parts += ["<h5>Topping</h5>"] + [k["check"](l, c, d, i) for i, (l, c, d) in enumerate(CHECKS)]
        if k["switch"]:
            parts += ["<h5>Cài đặt</h5>"] + [k["switch"](l, c, d, i) for i, (l, c, d) in enumerate(SWITCH)]
        body = "<main class='container'>" + "\n".join(parts) + "</main>"
    else:
        k = CUSTOM[name]
        css = CUSTOM_BASE + k["css"]
        for v, x in k["vars"].items():
            css = css.replace(v, x)
        head = f"<style>{css}</style>"
        def row(t, l, c, d):
            cls = "row" + (" dis" if d else "") + (" right" if k.get("right") else "")
            inp = f'<input type="{t}" name="r"{a(c,d)}>' if t == "radio" else f'<input type="checkbox"{a(c,d)}>'
            return f'<label class="{cls}">' + (f"<span>{l}</span>{inp}" if k.get("right") else f"{inp}<span>{l}</span>") + "</label>"
        parts = ["<h3>Kích cỡ *</h3>"] + [row("radio", *x) for x in RADIOS] + ["<h3>Topping</h3>"] + [row("checkbox", *x) for x in CHECKS]
        body = "\n".join(parts)
    kinds = [("radio", RADIOS), ("checkbox", CHECKS)] + ([("switch", SWITCH)] if name in KITS and KITS[name]["switch"] else [])
    for kind, items in kinds:
        for l, c, d in items:
            st = ("on" if c else "off") if kind == "switch" else ("checked" if c else "unchecked")
            truth.append({"kind": kind, "state": st, "disabled": bool(d), "label": l})
    doc = f'<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{head}</head><body>{body}</body></html>'
    open(os.path.join(D, "pages", name + ".html"), "w").write(doc)
    return truth

T = {n: page(n) for n in list(KITS) + list(CUSTOM)}
json.dump(T, open(os.path.join(D, "truth_pages.json"), "w"), ensure_ascii=False, indent=1)
print(list(T))
