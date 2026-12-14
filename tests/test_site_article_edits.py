import json
import shutil
import tempfile
import unittest
from pathlib import Path
from scripts.site_article_edits import apply_request, apply_inbox_request, inbox_edit_plan, git_blob, original_markdown, process, DIR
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
            from PIL import Image
            replacement_name="owner-"+"d"*32+".webp"
            replacement_upload=root/DIR/"uploads"/SID/replacement_name
            replacement_upload.parent.mkdir(parents=True,exist_ok=True)
            Image.effect_noise((800,450),30).convert("RGB").save(replacement_upload,"WEBP",quality=70)
            replacement_req={"schema_version":1,"article_id":SID,"request_id":"d"*32,
                             "base_sha":git_blob(path),"article_markdown":body,
                             "cover_replacement":{"name":replacement_name,"sha":git_blob(replacement_upload)}}
            replacement_outputs=apply_request(root,SID,replacement_req)
            replacement_source=json.loads(replacement_outputs[path])
            self.assertEqual(replacement_source,dict(approved_article(root,SID),cover=replacement_source["cover"]))
            self.assertNotEqual(replacement_source["cover"],original["cover"])
            self.assertEqual(replacement_outputs[root/replacement_source["cover"]],replacement_upload.read_bytes())
            self.assertFalse((root/replacement_source["cover"]).exists())
            self.assertEqual(json.loads(replacement_outputs[root/"news.json"]),
                             [dict(r,cover=replacement_source["cover"]) if r["id"]==SID else r for r in records])
            new_items=ET.fromstring(replacement_outputs[root/"dzen-rss.xml"]).findall("./channel/item")
            self.assertEqual(new_items[0].findtext("guid"),before_items[0].findtext("guid"))
            self.assertEqual(new_items[0].findtext("pubDate"),before_items[0].findtext("pubDate"))
            self.assertIn("cover-owner-"+"d"*32+".jpg",new_items[0].find("enclosure").get("url"))
            self.assertEqual(replacement_outputs[root/"assets/dzen"/SID/("cover-owner-"+"d"*32+".jpg")][:2],b"\xff\xd8")
            with self.assertRaisesRegex(ValueError,"hash"):
                apply_request(root,SID,dict(replacement_req,cover_replacement=dict(replacement_req["cover_replacement"],sha="0"*40)))
            replacement_upload.unlink()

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
            # Publication won the race: exact transferred inbox source is
            # still the base of the public edition, so preserve the upload.
            snapshot=root/"editorial_inbox/stories"/(SID+".json")
            snapshot.parent.mkdir(parents=True,exist_ok=True)
            snapshot.write_text(json.dumps({"article_markdown":current}),encoding="utf-8")
            queued=dict(request,target="inbox",base_sha=git_blob(snapshot))
            race_outputs, applied=apply_inbox_request(root,SID,queued)
            self.assertTrue(applied)
            self.assertEqual(race_outputs[asset],upload.read_bytes())
            self.assertIn(jpeg,race_outputs)
            with self.assertRaisesRegex(ValueError,"published or changed"):
                apply_inbox_request(root,SID,dict(queued,base_sha="0"*40))
            second="owner-"+"c"*32+".webp"
            second_upload=upload.parent/second
            second_upload.write_bytes(upload.read_bytes())
            batch=dict(request,article_markdown=added+"\n\n![Вторая картинка](illustrations/"+SID+"/"+second+")",
                       illustrations=[request["illustration"],{"name":second,"sha":git_blob(second_upload)}])
            batch.pop("illustration")
            batch_outputs=apply_request(root,SID,batch)
            self.assertIn(asset,batch_outputs)
            self.assertIn(asset.parent/second,batch_outputs)
            self.assertIn("editorial-carousel",batch_outputs[root/"articles"/SID/"index.html"])
            self.assertIn("inline-"+second+".jpg",batch_outputs[root/"dzen-rss.xml"])
            self.assertIn("inline-"+name+".jpg",batch_outputs[root/"dzen-rss.xml"])
            self.assertFalse((asset.parent/second).exists())
            bad=dict(batch,illustrations=[batch["illustrations"][0],{"name":second,"sha":"0"*40}])
            with self.assertRaisesRegex(ValueError,"hash"):
                apply_request(root,SID,bad)
            self.assertFalse(asset.exists())
            second_upload.unlink()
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


class QueuedArticleEditTests(unittest.TestCase):
    def test_intake_atomic_write_replay_conflict_and_retained_upload(self):
        import subprocess
        from PIL import Image
        slug="queue-fixture"
        body="\n\n".join(("Это утверждённая статья для теста редакционной очереди. "*4).strip() for _ in range(3))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"checkout";root.mkdir()
            remote=Path(tmp)/"remote.git"
            subprocess.run(["git","init","--bare",str(remote)],check=True,capture_output=True)
            def git(*args):
                return subprocess.run(["git",*args],cwd=root,check=True,capture_output=True).stdout
            git("init","-b","main")
            git("config","user.name","test");git("config","user.email","test@example.org")
            (root/"news.json").write_text("[]")
            git("add","news.json");git("commit","-m","initial")
            git("remote","add","origin",str(remote));git("switch","-c","editorial-intake")
            path=root/"editorial_inbox/stories"/(slug+".json")
            path.parent.mkdir(parents=True)
            doc={"schema_version":1,"id":slug,"status":"editor_approved","approved_by":"human_editor",
                 "approved_at":"2026-01-01","title":"Контрольная статья очереди",
                 "dzen_title":"Контрольная статья очереди","summary":"Тестовая статья",
                 "rubric":"news","section":"НОВОСТИ ИИ","site_queue":"priority",
                 "source_url":"https://example.org/news","source_title":"Тестовый источник",
                 "related_dzen_ids":[],"article_markdown":body}
            path.write_text(json.dumps(doc,ensure_ascii=False),encoding="utf-8")
            sha=git_blob(path)
            git("add","editorial_inbox");git("commit","-m","first approved arrival")
            first=git("log","-1","--format=%H","--",str(path.relative_to(root))).strip()
            git("push","-u","origin","editorial-intake");git("switch","main")
            name="owner-"+"1"*32+".webp"
            upload=root/DIR/"uploads"/slug/name
            upload.parent.mkdir(parents=True)
            Image.effect_noise((1133,310),50).convert("RGB").save(upload,"WEBP",quality=80)
            self.assertGreaterEqual(upload.stat().st_size,5000)
            self.assertLessEqual(upload.stat().st_size,450000)
            added=body+"\n\n![Дополнительная картинка](illustrations/"+slug+"/"+name+")"
            req={"schema_version":1,"article_id":slug,"request_id":"2"*32,"base_sha":sha,
                 "target":"inbox","article_markdown":added,"illustration":{"name":name,"sha":git_blob(upload)}}
            original=git("show","origin/editorial-intake:editorial_inbox/stories/"+slug+".json")
            with self.assertRaisesRegex(ValueError,"changed since opening"):
                inbox_edit_plan(root,slug,dict(req,base_sha="0"*40),original)
            # Batch validation must not mutate Git when any file is invalid.
            second="owner-"+"4"*32+".webp"
            second_file=upload.parent/second
            second_file.write_bytes(upload.read_bytes())
            batch_body=added+"\n\n![Вторая картинка](illustrations/"+slug+"/"+second+")"
            batch=dict(req,article_markdown=batch_body,illustrations=[req["illustration"],{"name":second,"sha":git_blob(second_file)}])
            batch.pop("illustration")
            bad=dict(batch,illustrations=[batch["illustrations"][0],{"name":second,"sha":"0"*40}])
            before_head=git("rev-parse","origin/editorial-intake")
            with self.assertRaisesRegex(ValueError,"hash"):
                apply_inbox_request(root,slug,bad)
            self.assertEqual(git("rev-parse","origin/editorial-intake"),before_head)
            self.assertEqual(apply_inbox_request(root,slug,batch),({},True))
            self.assertEqual(git("show","origin/editorial-intake:editorial_inbox/illustrations/"+slug+"/"+second),second_file.read_bytes())
            self.assertEqual(apply_inbox_request(root,slug,batch),({},True))
            # Continue the existing receipt/replay tests with the batch.
            req=batch
            added=batch_body
            self.assertEqual(apply_inbox_request(root,slug,req),({},True))
            fresh=git("show","origin/editorial-intake:editorial_inbox/stories/"+slug+".json")
            self.assertEqual(json.loads(fresh),dict(doc,article_markdown=added))
            self.assertEqual(git("show","origin/editorial-intake:editorial_inbox/illustrations/"+slug+"/"+name),upload.read_bytes())
            head=git("rev-parse","origin/editorial-intake")
            self.assertEqual(git("log","--diff-filter=A","--reverse","--format=%H","origin/editorial-intake","--",str(path.relative_to(root))).strip(),first)
            self.assertEqual(apply_inbox_request(root,slug,req),({},True))
            self.assertEqual(git("rev-parse","origin/editorial-intake"),head)
            # A receipt retry must not rewrite the intake branch or discard a
            # rejected file. Main's published catalog remains untouched.
            request=root/DIR/"requests"/(slug+".json")
            request.parent.mkdir(parents=True)
            request.write_text(json.dumps(req))
            process(root)
            self.assertFalse(upload.exists())
            self.assertFalse(second_file.exists())
            self.assertEqual(json.loads((root/DIR/"receipts"/request.name).read_text())["status"],"applied")
            upload.parent.mkdir(parents=True,exist_ok=True)
            Image.effect_noise((800,480),50).convert("RGB").save(upload,"WEBP",quality=80)
            rejected=dict(req,request_id="3"*32,base_sha="0"*40,
                          article_markdown=added+"\n\nИзменённый текст.",
                          illustration={"name":name,"sha":git_blob(upload)})
            rejected.pop("illustrations",None)
            request.write_text(json.dumps(rejected))
            process(root)
            receipt=json.loads((root/DIR/"receipts"/request.name).read_text())
            self.assertEqual(receipt["status"],"rejected")
            self.assertEqual(receipt["retained_illustration"],name)
            self.assertTrue(upload.is_file())
            self.assertEqual((root/"news.json").read_text(),"[]")
            self.assertEqual(git("rev-parse","origin/editorial-intake"),head)
