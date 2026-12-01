import json
import shutil
import tempfile
import unittest
from pathlib import Path
from scripts.site_article_edits import apply_request, git_blob, original_markdown, process, DIR
from scripts.publish_approved_article import approved_article
from scripts.site_rich_text import markdown_to_blocks
from scripts.build_dzen_rss import CONTENT_NS, render_bundle
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
SID="russian-ai-subscriptions-investigation-20261127"

class ArticleEditTests(unittest.TestCase):
    def test_real_source_correction_preserves_identity_and_original(self):
        # Use a real published snapshot, not a synthetic renderer stub.
        source=ROOT/"content/approved"/(SID+".json")
        original=json.loads(source.read_text())
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for rel in ["news.json","data/entity_registry.json","data/dossier.json",
                        "data/dzen_rss_export.json","data/editorial_full_catalog_snapshot.json",
                        "content/approved/"+SID+".json","articles/"+SID+"/index.html",original["cover"]]:
                src=ROOT/rel
                if src.is_file():
                    dest=root/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
            # Independent test cutover: the real article predates production
            # RSS activation. Simulate a draft item that has acquired a
            # confirmed Dzen counterpart; its GUID and content must survive.
            (root/"data/dzen_rss_export.json").write_text(json.dumps({
                "schema_version":1,"mode":"draft",
                "cutover_at_utc":original["published_at_utc"],"max_items":40}))
            records=json.loads((root/"news.json").read_text())
            row=next(r for r in records if r["id"]==SID)
            row.setdefault("site_first_dzen_id","0123456789abcdef01234567")
            (root/"news.json").write_text(json.dumps(records,ensure_ascii=False))
            marker=ROOT/DIR/"applied"/(SID+".json")
            if marker.is_file():
                target=root/DIR/"applied"/marker.name
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(marker,target)
            assets=ROOT/"assets/editorial/inline"/SID
            if assets.exists():
                shutil.copytree(assets,root/"assets/editorial/inline"/SID)
            before_xml, derivatives=render_bundle(root,records)
            before_items=ET.fromstring(before_xml).findall("./channel/item")
            self.assertEqual(len(before_items),1)
            self.assertTrue(derivatives)
            for dest,value in derivatives.items():
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(value)
            path=root/"content/approved"/(SID+".json")
            body=original["article_markdown"]
            source_original=original.get("original_article_markdown",body)
            req={"schema_version":1,"article_id":SID,"request_id":"a"*32,
                 "base_sha":git_blob(path),"article_markdown":body+"\n\n**Контрольная тестовая правка.**"}
            outputs=apply_request(root,SID,req)
            self.assertIn(path,outputs)
            new=json.loads(outputs[path])
            self.assertEqual(new["original_article_markdown"],source_original)
            for key in ("slug","title","cover","published_at_utc","source_url"):
                self.assertEqual(original[key],new[key])
            for dest,value in outputs.items():
                dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(value)
            self.assertEqual(approved_article(root,SID)["article_markdown"],req["article_markdown"])
            self.assertEqual(original_markdown(root,new),source_original)
            after_items=ET.parse(root/"dzen-rss.xml").findall("./channel/item")
            self.assertEqual(len(after_items),1)
            self.assertEqual(after_items[0].findtext("guid"),before_items[0].findtext("guid"))
            self.assertEqual(after_items[0].findtext("pubDate"),before_items[0].findtext("pubDate"))
            self.assertEqual({c.text for c in after_items[0].findall("category")},
                             {"native-draft","format-article"})
            self.assertIn("<b>Контрольная тестовая правка.</b>",
                          after_items[0].findtext("{"+CONTENT_NS+"}encoded"))
            for dest,value in derivatives.items():
                self.assertEqual(dest.read_bytes(),value)
            self.assertIn("<strong>",(root/"articles"/SID/"index.html").read_text())
            with self.assertRaisesRegex(ValueError,"changed since opening"):
                apply_request(root,SID,req)
            req["base_sha"]=git_blob(path)
            # Remove exactly one existing image rather than relying on its caption.
            import re
            req["article_markdown"]=re.sub(r"^!\[[^\n]+\]\([^\n]+\)\s*$","",req["article_markdown"],count=1,flags=re.M)
            with self.assertRaisesRegex(ValueError,"images and their order"):
                apply_request(root,SID,req)
            from PIL import Image
            name="owner-"+"b"*32+".webp"
            upload=root/DIR/"uploads"/SID/name
            upload.parent.mkdir(parents=True,exist_ok=True)
            Image.new("RGB",(800,500),"#b8c1d0").save(upload,"WEBP")
            asset=root/"assets/editorial/inline"/SID/name
            jpeg=root/"assets/dzen"/SID/("inline-"+name+".jpg")
            current=json.loads(path.read_text())["article_markdown"]
            added=current+"\n\n![Новая картинка](illustrations/"+SID+"/"+name+")"
            request={"schema_version":1,"article_id":SID,"request_id":"b"*32,
                     "base_sha":git_blob(path),"article_markdown":added,
                     "illustration":{"name":name,"sha":git_blob(upload)}}
            bad=dict(request,illustration=dict(request["illustration"],sha="0"*40))
            with self.assertRaisesRegex(ValueError,"hash"):
                apply_request(root,SID,bad)
            self.assertFalse(asset.exists())
            bad=dict(request,article_markdown=current)
            with self.assertRaisesRegex(ValueError,"exactly once"):
                apply_request(root,SID,bad)
            outputs=apply_request(root,SID,request)
            self.assertFalse(asset.exists())
            self.assertEqual(outputs[asset],upload.read_bytes())
            self.assertIn(jpeg,outputs)
            reqpath=root/DIR/"requests"/(SID+".json")
            reqpath.parent.mkdir(parents=True,exist_ok=True)
            reqpath.write_text(json.dumps(request),encoding="utf-8")
            process(root)
            self.assertFalse(upload.exists())
            self.assertTrue(asset.is_file())
            self.assertTrue(jpeg.is_file())
            self.assertIn(name,(root/"articles"/SID/"index.html").read_text())
            self.assertIn("inline-"+name+".jpg",(root/"dzen-rss.xml").read_text())
            self.assertEqual(approved_article(root,SID)["article_markdown"],added)
            again=dict(request,request_id="c"*32,base_sha=git_blob(path),article_markdown=added+"\n\nЕщё одна правка.")
            again.pop("illustration")
            self.assertIn(path,apply_request(root,SID,again))
            table_edit=dict(again, article_markdown=added+"\n\n| Тест | Число |\n| --- | --- |\n| Новый | 123 |")
            table_outputs=apply_request(root,SID,table_edit)
            new_tables=[p for p,v in table_outputs.items() if p.parent==root/"assets/dzen"/SID and p.name.startswith("table-")]
            self.assertEqual(len(new_tables),1)
            self.assertIn(new_tables[0].name,table_outputs[root/"dzen-rss.xml"])
            self.assertIn('<table class="editorial-table">',table_outputs[root/"articles"/SID/"index.html"])
            again["article_markdown"]=current
            with self.assertRaisesRegex(ValueError,"images and their order"):
                apply_request(root,SID,again)
