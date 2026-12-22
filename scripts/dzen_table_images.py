"""Offline Pillow port of admin/dzen-tables.js: immutable Dzen JPEGs."""
import hashlib
import io
import json
import math
import re
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from scripts.site_rich_text import inline_html, _validate_table

VERSION = "pillow-v1"
FONT, LINE, PAD, MARGIN, TOP, FOOT, MAX_PAGE = 32, 44, 22, 48, 118, 76, 2400
TABLE_NAME = re.compile(r"table-\d{2,3}-[0-9a-f]{24}-part-\d{3}-of-\d{3}\.jpg\Z")

class CellParser(HTMLParser):
    def __init__(self, header=False):
        super().__init__(convert_charrefs=True)
        self.header, self.tags, self.runs, self.links = header, [], [], []
    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "a":
            self.links.append(dict(attrs)["href"])
    def handle_endtag(self, tag):
        if tag in self.tags:
            self.tags.remove(tag)
    def handle_data(self, data):
        style = "bold" if self.header or "strong" in self.tags else (
            "italic" if "em" in self.tags else "normal")
        self.runs.append((data, style, "a" in self.tags, "del" in self.tags))

def cell(value, header=False):
    parser = CellParser(header)
    parser.feed(inline_html(value))
    return parser

def table_links(block):
    return list(dict.fromkeys(url for row in [block["headers"], *block["rows"]]
                              for value in row for url in cell(value).links))

@lru_cache(maxsize=16)
def font(style="normal", size=FONT):
    from PIL import ImageFont
    return ImageFont.truetype({"normal":"DejaVuSans.ttf","bold":"DejaVuSans-Bold.ttf",
                               "italic":"DejaVuSans-Oblique.ttf"}[style], size)

def wrap(value, width, header=False):
    lines, line, used = [], [], 0
    def flush():
        nonlocal line, used
        lines.append((line, used))
        line, used = [], 0
    def add(word, style, link, strike):
        nonlocal used
        w = font(style).getlength(word)
        if line and used + w > width:
            flush()
        if not line and word.isspace():
            return
        line.append((word, style, link, strike, w))
        used += w
    for text, style, link, strike in cell(value, header).runs:
        for word in re.findall(r"\s+|\S+", text):
            if font(style).getlength(word) <= width:
                add(word, style, link, strike)
            else:
                for ch in word:
                    add(ch, style, link, strike)
    if line or not lines:
        flush()
    return lines

def layout(block):
    n = len(block["headers"])
    width = max(1600, min(3200, 96 + n * 256))
    available = width - 2 * MARGIN
    weights = [max(1, min(3.3, math.sqrt(max(1, len(h), *(len(row[i]) for row in block["rows"])) / 12)))
               for i, h in enumerate(block["headers"])]
    columns = [int(145 + (available - 145*n)*w/sum(weights)) for w in weights]
    columns[-1] += available - sum(columns)
    def make(row, header=False):
        return [wrap(v, columns[i]-2*PAD, header) for i, v in enumerate(row)]
    def height(row):
        return max(map(len, row))*LINE+2*PAD
    header = make(block["headers"], True)
    hh = height(header)
    if hh+TOP+FOOT+LINE+2*PAD > MAX_PAGE:
        raise ValueError("Table header cannot fit on a readable page")
    max_lines = (MAX_PAGE-TOP-FOOT-hh-2*PAD)//LINE
    pages, current, h = [], [], TOP+hh+FOOT
    for i, row in enumerate(block["rows"]):
        lines = make(row)
        for start in range(0, max(map(len,lines)), max_lines):
            fragment = [x[start:start+max_lines] for x in lines]
            rh = height(fragment)
            if current and h+rh > MAX_PAGE:
                pages.append((current,h))
                current,h = [],TOP+hh+FOOT
            current.append((i,fragment,rh))
            h += rh
    if current:
        pages.append((current,h))
    if not 1 <= len(pages) <= 999:
        raise ValueError("Too many table image parts")
    return width,columns,header,hh,pages

def draw(block, number, plan, index):
    from PIL import Image, ImageDraw
    width,columns,header,hh,pages = plan
    rows,h = pages[index]
    image = Image.new("RGB",(width,h),"#f6f3eb")
    d = ImageDraw.Draw(image)
    d.rectangle((MARGIN,36,MARGIN+66,88), fill="#9b482a")
    d.text((MARGIN+33,62),"ХПИ",font=font("bold",25),fill="white",anchor="mm")
    d.text((MARGIN+84,51),"ХРОНИКИ ПИКИРУЮЩЕГО ИИ",font=font("bold",29),fill="#242b28",anchor="lm")
    label = "ТАБЛИЦА "+str(number)
    if len(pages)>1:
        label += "  /  ЧАСТЬ "+str(index+1)+" ИЗ "+str(len(pages))
    d.text((MARGIN+84,79),label,font=font("normal",22),fill="#626b63",anchor="lm")
    y = TOP
    def paint(row, rh, idx, is_header=False):
        nonlocal y
        d.rectangle((MARGIN,y,width-MARGIN,y+rh),fill="#233b30" if is_header else ("#fffdf6" if idx%2==0 else "#eae5db"))
        x=MARGIN
        for i,lines in enumerate(row):
            col=columns[i]
            for j,(runs,lw) in enumerate(lines):
                dx=x+PAD if block["align"][i]=="left" else (x+col-PAD-lw if block["align"][i]=="right" else x+(col-lw)/2)
                for text,style,link,strike,w in runs:
                    color="white" if is_header else ("#9b482a" if link else "#242b28")
                    d.text((dx,y+PAD+LINE/2+j*LINE),text,font=font(style),fill=color,anchor="lm")
                    if strike:
                        middle = y+PAD+LINE/2+j*LINE
                        d.line((dx,middle,dx+w,middle),fill=color,width=2)
                    dx += w
            d.line((x+col,y,x+col,y+rh),fill="#52695b" if is_header else "#d6d7ce")
            x+=col
        d.line((MARGIN,y+rh,width-MARGIN,y+rh),fill="#d6d7ce")
        y+=rh
    paint(header,hh,0,True)
    for i,row,rh in rows:
        paint(row,rh,i)
    d.text((MARGIN,h-FOOT/2),"iipike.ru",font=font("bold",23),fill="#626b63",anchor="lm")
    buf=io.BytesIO()
    image.save(buf,"JPEG",quality=94,subsampling=0,optimize=True,progressive=False)
    return buf.getvalue()

def table_images(root, sid, block, number, *, reuse=True):
    """Ordered immutable image paths and bytes; cache includes source and version."""
    from PIL import Image
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", sid):
        raise ValueError("Invalid table article ID")
    _validate_table(block)
    version = VERSION + "-strike" if any(strike for row in [block["headers"], *block["rows"]] for value in row for _, _, _, strike in cell(value).runs) else VERSION
    key=hashlib.sha256(json.dumps([version,number,block],ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:24]
    directory=Path(root)/"assets/dzen"/sid
    if directory.is_symlink():
        raise ValueError("Unexpected table directory symlink")
    prefix=f"table-{number:02d}-{key}-part-"
    existing=sorted(directory.glob(prefix+"*.jpg"))
    def names(total):
        return [directory/(prefix+f"{i:03d}-of-{total:03d}.jpg") for i in range(1,total+1)]
    if existing and reuse:
        if existing!=names(len(existing)):
            raise ValueError("Incomplete cached Dzen table image set")
        result=[]
        for p in existing:
            if p.is_symlink():
                raise ValueError("Unexpected table image symlink")
            raw=p.read_bytes()
            with Image.open(io.BytesIO(raw)) as im:
                if im.format!="JPEG" or not 1600<=im.width<=3200 or not 1<=im.height<=MAX_PAGE:
                    raise ValueError("Invalid cached Dzen table image")
                im.verify()
            result.append((p,raw))
        return result
    plan=layout(block)
    return [(p,draw(block,number,plan,i)) for i,p in enumerate(names(len(plan[-1])))]
