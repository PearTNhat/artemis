"""Pages with text fields and buttons, enabled and disabled, drawn by real CSS kits and common custom styles.
Truth comes from the markup: fields_truth.json {page: [{kind: input|button, disabled, label, filled}]}."""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
INPUTS = [("Họ và tên", "Nhập họ tên", "", 0), ("Email", "", "an@example.com", 0),
          ("Mã giới thiệu", "Nhập mã giới thiệu", "", 1), ("Tỉnh/Thành", "", "Hà Nội", 1)]
BUTTONS = [("Tiếp tục", "primary", 0), ("Thanh toán", "primary", 1), ("Huỷ", "secondary", 0), ("Gửi lại mã", "secondary", 1)]

def dis(d):
    return " disabled" if d else ""

def iv(ph, val):
    return (f' placeholder="{ph}"' if ph else "") + (f' value="{val}"' if val else "")

KITS = {
 "bootstrap": dict(css="bootstrap.css",
   inp=lambda lab, ph, val, d: f'<div class="mb-3"><label class="form-label">{lab}</label><input class="form-control" type="text"{iv(ph,val)}{dis(d)}></div>',
   btn=lambda t, k, d: f'<button class="btn {"btn-primary" if k == "primary" else "btn-outline-secondary"} w-100 mb-3"{dis(d)}>{t}</button>'),
 "pico": dict(css="pico.css",
   inp=lambda lab, ph, val, d: f'<label>{lab}<input type="text"{iv(ph,val)}{dis(d)}></label>',
   btn=lambda t, k, d: f'<button class="{"" if k == "primary" else "secondary outline"}"{dis(d)} style="width:100%">{t}</button>'),
 "materialize": dict(css="materialize.css",
   inp=lambda lab, ph, val, d: f'<div class="input-field"><input type="text"{iv(ph,val)}{dis(d)}><label class="active">{lab}</label></div>',
   btn=lambda t, k, d: f'<p><a class="btn{"" if k == "primary" else "-flat"} {"disabled" if d else ""}" style="width:100%">{t}</a></p>'),
 "spectre": dict(css="spectre.css",
   inp=lambda lab, ph, val, d: f'<div class="form-group"><label class="form-label">{lab}</label><input class="form-input" type="text"{iv(ph,val)}{dis(d)}></div>',
   btn=lambda t, k, d: f'<p><button class="btn {"btn-primary" if k == "primary" else ""} btn-block"{dis(d)}>{t}</button></p>'),
 "bulma": dict(css="bulma.css",
   inp=lambda lab, ph, val, d: f'<div class="field"><label class="label">{lab}</label><input class="input" type="text"{iv(ph,val)}{dis(d)}></div>',
   btn=lambda t, k, d: f'<p class="mb-3"><button class="button {"is-primary" if k == "primary" else "is-light"} is-fullwidth"{dis(d)}>{t}</button></p>'),
}
BASE = """body{font:17px system-ui,sans-serif;margin:0;padding:14px 18px;background:BG;color:FG}
label{display:block;font-size:14px;color:LAB;margin:14px 0 6px} input{width:100%;box-sizing:border-box;font:17px system-ui;color:FG}
input::placeholder{color:PH} button{width:100%;font:600 17px system-ui;margin-top:14px;padding:14px;border:0}"""
CUSTOM = {
 "underline": dict(vars=dict(BG="#fff", FG="#202124", LAB="#5f6368", PH="#9aa0a6"), css="""
   input{border:0;border-bottom:1px solid #9aa0a6;padding:10px 0;background:transparent}
   input:disabled{border-bottom:1px dotted #ccc;color:#b0b0b0}
   button{background:#1a73e8;color:#fff;border-radius:4px} button.secondary{background:transparent;color:#1a73e8}
   button:disabled{background:#e0e0e0;color:#a0a0a0} button.secondary:disabled{background:transparent;color:#bdbdbd}"""),
 "filled_grey": dict(vars=dict(BG="#fff", FG="#1d1b20", LAB="#49454f", PH="#79747e"), css="""
   input{border:0;border-bottom:2px solid #79747e;border-radius:6px 6px 0 0;background:#ece6f0;padding:16px 12px}
   input:disabled{background:#f5f3f7;border-bottom-color:#d8d4dc;color:#b8b4bc}
   button{background:#6750a4;color:#fff;border-radius:22px} button.secondary{background:#fff;color:#6750a4;border:1px solid #79747e}
   button:disabled{background:#e6e1e9;color:#a8a4ac} button.secondary:disabled{background:#fff;color:#c9c5cd;border-color:#e6e1e9}"""),
 "dark": dict(vars=dict(BG="#121212", FG="#ececec", LAB="#a0a0a0", PH="#777"), css="""
   input{border:1px solid #5f5f5f;border-radius:8px;background:#1e1e1e;padding:14px 12px}
   input:disabled{border-color:#2e2e2e;background:#181818;color:#5a5a5a}
   button{background:#4db6ac;color:#002b27;border-radius:8px} button.secondary{background:transparent;color:#4db6ac;border:1px solid #4db6ac}
   button:disabled{background:#2a2a2a;color:#5f5f5f} button.secondary:disabled{color:#3f5f5c;border-color:#2e3f3d}"""),
 "pill_grey_cta_green": dict(vars=dict(BG="#fff", FG="#1c1c1c", LAB="#6b6b6b", PH="#a3a3a3"), css="""
   input{border:0;border-radius:24px;background:#f2f2f2;padding:14px 18px}
   input:disabled{background:#f8f8f8;color:#c4c4c4}
   button{background:#00b14f;color:#fff;border-radius:24px} button.secondary{background:#e8f7ee;color:#00b14f}
   button:disabled{background:#a6e3c0;color:#fff} button.secondary:disabled{background:#f3f3f3;color:#c8c8c8}"""),
 "outlined": dict(vars=dict(BG="#fff", FG="#222", LAB="#555", PH="#999"), css="""
   input{border:1px solid #bdbdbd;border-radius:4px;padding:14px 12px;background:#fff}
   input:disabled{border-color:#e8e8e8;background:#fafafa;color:#bdbdbd}
   button{background:#ee4d2d;color:#fff;border-radius:2px} button.secondary{background:#fff;color:#ee4d2d;border:1px solid #ee4d2d}
   button:disabled{background:#f5a594;color:#fff} button.secondary:disabled{color:#f5b8ab;border-color:#f8d4cc}"""),
}

def page(name):
    if name in KITS:
        k = KITS[name]
        head = f'<link rel="stylesheet" href="../css/{k["css"]}"><style>body{{padding:14px 18px;font-size:17px}}</style>'
        body = "<main class='container'>" + "".join(k["inp"](*x) for x in INPUTS) + "".join(k["btn"](*x) for x in BUTTONS) + "</main>"
    else:
        k = CUSTOM[name]; css = BASE + k["css"]
        for v, x in k["vars"].items():
            css = css.replace(v, x)
        head = f"<style>{css}</style>"
        body = "".join(f'<label>{lab}</label><input type="text"{iv(ph,val)}{dis(d)}>' for lab, ph, val, d in INPUTS)
        body += "".join(f'<button class="{"" if kk == "primary" else "secondary"}"{dis(d)}>{t}</button>' for t, kk, d in BUTTONS)
    doc = (f'<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" '
           f'content="width=device-width,initial-scale=1">{head}</head><body>{body}</body></html>')
    open(os.path.join(D, "pages", "fields_" + name + ".html"), "w").write(doc)
    return ([{"kind": "input", "disabled": bool(d), "label": val or ph, "filled": bool(val), "field": lab} for lab, ph, val, d in INPUTS]
            + [{"kind": "button", "disabled": bool(d), "label": t, "variant": kk} for t, kk, d in BUTTONS])

os.makedirs(os.path.join(D, "pages"), exist_ok=True)
T = {n: page(n) for n in list(KITS) + list(CUSTOM)}
json.dump(T, open(os.path.join(D, "fields_truth.json"), "w"), ensure_ascii=False, indent=1)
print(list(T))
