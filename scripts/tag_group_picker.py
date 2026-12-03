import json
import os
import re
import time

import gradio as gr
import requests

from modules import scripts, script_callbacks

EXT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(EXT_DIR, "data")
GROUPS_FILE = os.path.join(DATA_DIR, "groups.json")
NG_FILE = os.path.join(DATA_DIR, "ng.txt")
ALIAS_FILE = os.path.join(DATA_DIR, "aliases.json")
NAMES_FILE = os.path.join(DATA_DIR, "names_ja.json")

BASE_URL = "https://danbooru.donmai.us"
HEADERS = {"User-Agent": "sd-webui-tag-group-picker/1.0"}
LINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
HEADING_RE = re.compile(r"^h([1-6])(?:#[^.]*)?\.\s+(.*)$", flags=re.IGNORECASE)

prompt_boxes = {}


# ---------- data ----------

def load_groups():
    if not os.path.exists(GROUPS_FILE):
        return {}
    with open(GROUPS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def load_ng():
    if not os.path.exists(NG_FILE):
        return set()
    with open(NG_FILE, "r", encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()}


def load_aliases():
    if not os.path.exists(ALIAS_FILE):
        return {}
    with open(ALIAS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def name_label(text, a):
    if a and os.path.exists(NAMES_FILE):
        with open(NAMES_FILE, "r", encoding="utf-8") as f:
            ja = json.load(f).get(text)
        if ja:
            return f"{text}\n({ja})"
    return text


def save_ng(ng):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(NG_FILE, "w", encoding="utf-8") as f:
        for tag in sorted(ng):
            f.write(tag + "\n")


# ---------- fetch from danbooru ----------

def get_wiki(title):
    r = requests.get(f"{BASE_URL}/wiki_pages.json", headers=HEADERS,
                     params={"search[title]": title, "limit": 1}, timeout=30)
    r.raise_for_status()
    data = r.json()
    return data[0] if data else None


def link_target(link):
    return link.split("|", 1)[0].strip()


def is_skip(text):
    t = text.lower()
    return ("tag group:" in t or "tag_group:" in t or t.startswith("list of")
            or re.fullmatch(r"post\s*#\d+", t) is not None)


def extract_tags(lines):
    has_list = any(line.lstrip().startswith("*") for line in lines)
    tags = []
    for line in lines:
        if has_list and not line.lstrip().startswith("*"):
            continue
        for m in LINK_RE.finditer(line):
            target = link_target(m.group(1))
            if not target or is_skip(target):
                continue
            tag = target.replace("_", " ").lower()
            tag = tag.replace("(", r"\(").replace(")", r"\)")
            if tag not in tags:
                tags.append(tag)
    return tags


def split_sections(lines):
    heads = []
    for i, line in enumerate(lines):
        m = HEADING_RE.match(line.strip())
        if m and 4 <= int(m.group(1)) <= 6:
            title = LINK_RE.sub(lambda x: x.group(1).split("|")[-1], m.group(2)).strip()
            heads.append((i, int(m.group(1)), title))
    sections = []
    for idx, (start, level, title) in enumerate(heads):
        end = len(lines)
        has_child = False
        for j in range(idx + 1, len(heads)):
            if heads[j][1] <= level:
                end = heads[j][0]
                break
            has_child = True
        if has_child:
            continue
        path = [title]
        lv = level
        for j in range(idx - 1, -1, -1):
            if heads[j][1] < lv:
                path.insert(0, heads[j][2])
                lv = heads[j][1]
        sections.append((path, lines[start + 1:end]))
    return sections


def fetch_all(keep_ng, with_aliases, progress=gr.Progress()):
    top = get_wiki("tag_groups")
    if not top:
        return "tag_groups page not found"
    slugs = []
    for m in LINK_RE.finditer(top.get("body", "")):
        target = link_target(m.group(1))
        if target.lower().replace("_", " ").startswith("tag group:"):
            slug = target.split(":", 1)[1].strip()
            if slug and slug not in slugs:
                slugs.append(slug)

    groups = {}
    for slug in progress.tqdm(slugs, desc="Fetching"):
        page = get_wiki(f"tag group:{slug}")
        time.sleep(0.2)
        if not page:
            continue
        lines = (page.get("body") or "").splitlines()
        name = slug.replace("_", " ")
        sections = split_sections(lines)
        if sections:
            for path, sec_lines in sections:
                if path[-1].lower() == "see also":
                    continue
                tags = extract_tags(sec_lines)
                if tags:
                    groups[name + " / " + " - ".join(path)] = tags
        else:
            tags = extract_tags(lines)
            if tags:
                groups[name] = tags

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(GROUPS_FILE, "w", encoding="utf-8") as f:
        json.dump(groups, f, ensure_ascii=False, indent=1)
    if not keep_ng:
        save_ng(set())
    msg = f"Fetched {len(groups)} groups from {len(slugs)} pages"
    if with_aliases:
        msg += " / " + fetch_aliases(groups, progress)
    return msg


KANA_RE = re.compile(r"[぀-ヿ]")


def fetch_aliases(groups, progress):
    tags = []
    for ts in groups.values():
        for t in ts:
            if t not in tags:
                tags.append(t)
    titles = {t.replace(r"\(", "(").replace(r"\)", ")").replace(" ", "_"): t for t in tags}
    names = list(titles)
    aliases = {}
    for i in progress.tqdm(range(0, len(names), 200), desc="Fetching aliases"):
        r = requests.get(f"{BASE_URL}/wiki_pages.json", headers=HEADERS, timeout=60,
                         params={"search[title_comma]": ",".join(names[i:i + 200]),
                                 "only": "title,other_names", "limit": 1000})
        r.raise_for_status()
        time.sleep(0.2)
        for page in r.json():
            tag = titles.get(page.get("title"))
            others = [o.replace("_", " ") for o in page.get("other_names") or []]
            if tag and others:
                aliases[tag] = sorted(others, key=lambda o: not KANA_RE.search(o))
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(ALIAS_FILE, "w", encoding="utf-8") as f:
        json.dump(aliases, f, ensure_ascii=False, indent=1)
    return f"aliases for {len(aliases)} tags"


# ---------- ui ----------

def capture_prompt(component, **kwargs):
    elem_id = kwargs.get("elem_id")
    if elem_id in ("txt2img_prompt", "img2img_prompt"):
        prompt_boxes[elem_id] = component


script_callbacks.on_after_component(capture_prompt)


def hit(tag, q, aliases):
    if q in tag.replace("\\", ""):
        return True
    return any(q in a.lower() for a in aliases.get(tag, []))


def labeled(tags, a=True):
    aliases = load_aliases() if a else {}
    return [(f"{t}\n({aliases[t][0]})" if aliases.get(t) else t, t) for t in tags]


def norm(q):
    return (q or "").strip().lower().replace("_", " ")


def tag_choices(group, show_ng, q="", a=True):
    q = norm(q)
    groups = load_groups()
    al = load_aliases() if a else {}
    if q and not group:
        tags = []
        for ts in groups.values():
            for t in ts:
                if hit(t, q, al) and t not in tags:
                    tags.append(t)
    else:
        tags = [t for t in groups.get(group, []) if not q or hit(t, q, al)]
    ng = load_ng()
    if show_ng:
        return [t for t in tags if t in ng]
    return [t for t in tags if t not in ng]


def categories(q="", a=True):
    q = norm(q)
    al = load_aliases() if a else {}
    cats = []
    for key, ts in load_groups().items():
        cat = key.split(" / ", 1)[0]
        if cat not in cats and (not q or any(hit(t, q, al) for t in ts)):
            cats.append(cat)
    return [(name_label(c, a), c) for c in cats]


def group_choices(cat, q="", a=True):
    q = norm(q)
    al = load_aliases() if a else {}
    result = []
    for key, ts in load_groups().items():
        parts = key.split(" / ", 1)
        if parts[0] == cat and (not q or any(hit(t, q, al) for t in ts)):
            result.append((name_label(parts[1] if len(parts) > 1 else parts[0], a), key))
    return result


class TagGroupPicker(scripts.Script):
    def title(self):
        return "Tag Group Picker"

    def show(self, is_img2img):
        return scripts.AlwaysVisible

    def ui(self, is_img2img):
        prompt = prompt_boxes.get("img2img_prompt" if is_img2img else "txt2img_prompt")

        tab = "img2img" if is_img2img else "txt2img"
        with gr.Group(elem_id=f"tgp_modal_{tab}", elem_classes=["tgp-modal"]):
            with gr.Row():
                fetch_btn = gr.Button("Danbooruから取得")
                keep_ng = gr.Checkbox(label="NGを維持", value=True)
                with_aliases = gr.Checkbox(label="別名も取得", value=True)
                status = gr.Textbox(show_label=False, interactive=False)
            search = gr.Textbox(show_label=False, placeholder="タグを検索")
            with gr.Row(equal_height=False):
                cat = gr.Radio(label="Category", choices=categories(), elem_classes=["tgp-list"])
                group = gr.Radio(label="Group", choices=[], elem_classes=["tgp-list"])
                with gr.Column(elem_classes=["tgp-tags"]):
                    with gr.Row():
                        show_ng = gr.Checkbox(label="NGだけ表示", value=False)
                        use_alias = gr.Checkbox(label="別名", value=True)
                    tags = gr.CheckboxGroup(label="Tags", choices=[])
            with gr.Row():
                mode = gr.Radio(label="入れ方", choices=["カンマ区切り", "{a|b|c}"], value="カンマ区切り")
                insert_btn = gr.Button("Promptに入れる", variant="primary")
                ng_btn = gr.Button("選択をNG / NG解除")

        def refresh(g, s, q, a):
            return gr.update(choices=labeled(tag_choices(g, s, q, a), a), value=[])

        def do_search(q, s, a):
            return (gr.update(choices=categories(q, a), value=None),
                    gr.update(choices=[], value=None),
                    gr.update(choices=labeled(tag_choices(None, s, q, a), a), value=[]))

        search.change(do_search, [search, show_ng, use_alias], [cat, group, tags])
        cat.change(lambda c, q, a: gr.update(choices=group_choices(c, q, a), value=None), [cat, search, use_alias], [group])
        group.change(refresh, [group, show_ng, search, use_alias], [tags])
        show_ng.change(refresh, [group, show_ng, search, use_alias], [tags])
        def toggle_alias(q, c, g, s, a):
            if norm(q):
                return do_search(q, s, a)
            return (gr.update(choices=categories(q, a)),
                    gr.update(choices=group_choices(c, q, a)),
                    refresh(g, s, q, a))

        use_alias.change(toggle_alias, [search, cat, group, show_ng, use_alias], [cat, group, tags])

        def do_fetch(k, w, progress=gr.Progress()):
            msg = fetch_all(k, w, progress)
            return msg, gr.update(choices=categories(), value=None), ""

        fetch_btn.click(do_fetch, [keep_ng, with_aliases], [status, cat, search])

        def toggle_ng(selected, g, s, q, a):
            ng = load_ng()
            if s:
                ng -= set(selected)
            else:
                ng |= set(selected)
            save_ng(ng)
            return gr.update(choices=labeled(tag_choices(g, s, q, a), a), value=[])

        ng_btn.click(toggle_ng, [tags, group, show_ng, search, use_alias], [tags])

        if prompt is not None:
            def insert(selected, m, text):
                if not selected:
                    return text
                add = ", ".join(selected) if m == "カンマ区切り" else "{" + "|".join(selected) + "}"
                text = text.rstrip()
                if text and not text.endswith(","):
                    text += ","
                return (text + " " + add).strip()

            insert_btn.click(insert, [tags, mode, prompt], [prompt])

        return []
