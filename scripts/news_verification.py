"""Verification metadata and transactions; no second pool, no publication.

All writes are planned by the shared triage consumer and committed with its
immutable SHA-bound receipt. Reservations do not alter raw editorial statuses.
"""
import copy
import datetime as dt
import json
from pathlib import Path
from scripts import site_news_pool, editorial_routing

PATH = Path("data/editorial_verification.json")
WORKER = "hpii-news-verifier"
OWNER = "hpii-admin-owner"
CHIEF = "explicit_chief_editor_chat_command"
ADMIN = "explicit_owner_admin_confirmation"
ACTIONS = {"verification_bootstrap", "verification_claim", "verification_result",
           "verification_release", "verification_approve", "verification_send"}
DECISIONS = {"bomb", "hot", "full", "short", "merge", "manual", "reject", "defer"}
SORTER = "hpii-morning-triage"
CONCLUSIONS = {"confirmed", "partly_confirmed", "correction_required", "unconfirmed", "refuted"}
FACT_FIELDS = {"conclusion", "facts", "corrections", "limitations", "questions", "duplicate", "sources"}
UNKNOWN = "Причина предыдущего направления на проверку не сохранена. Требуется первичная оценка"
INITIAL = {
    87: ("В оригинальном письме ИИ напрямую не назван; связь с ИИ не доказана.",
         "Найти письмо Xbox, проверить контекст прогноза и наличие прямой связи с ИИ."),
    102: ("Вторичный источник Blocks & Files; требуется контроль первоисточника и новостной ценности.",
          "Найти объявление Edelbyte или инвесторов, проверить сумму, дату и актуальность."),
    117: ("Вторичный источник; требуется официальный релиз и дата.",
          "Найти релиз Vercel и документацию UI SDK; уточнить набор действий и новизну."),
    126: ("Вторичный источник Times of India; требуется первоисточник и дата.",
          "Найти сообщение CEPT и материалы презентации; проверить результаты и роль ИИ."),
    127: ("Вторичный источник Guardian; требуется контекст и точные формулировки.",
          "Найти парламентскую запись или заявление сенатора, проверить статус предложения."),
    160: ("В описании указан вторичный источник и необходимость проверки деталей экзамена.",
          "Найти официальное сообщение полиции/организаторов, проверить баллы, участников и способ применения ИИ."),
    166: ("В описании требуется уточнить дату выступления и цитаты.",
          "Найти оригинал выступления CoRL и сверить дату, слова Лекуна и контекст."),
    176: ("Вторичный источник; требуется контроль первоисточника.",
          "Найти сообщение SK hynix, проверить сумму в вонах, программу и сроки."),
    179: ("В описании требуется подтвердить предупреждение ФБР; возможный дубль ARTEX.",
          "Найти оригинальное предупреждение и сравнить с уже опубликованными сюжетами ARTEX."),
    189: ("Вторичный источник; условия и показатели требуют проверки.",
          "Найти сообщение компании/инвесторов, проверить раунд, сумму и технологию."),
    200: ("Описание опирается на заявление компании; заметка требует контроль первоисточника.",
          "Найти анонс True Voice AI, проверить доступность, дату и заявленные возможности."),
    248: ("В описании указан вторичный источник и необходимость проверки оригинала.",
          "Найти результаты MLPerf и сообщение NVIDIA, сверить условия сравнения и двукратное ускорение."),
    379: ("В описании оценки роста атак требуют проверки.",
          "Найти оригинальный материал WSJ и источники статистики; отделить подтверждённые случаи от оценок."),
    495: ("Ссылка ведёт на архив TechCrunch; точная публикация не установлена.",
          "Найти оригинальный материал и конкретное предложение актёрам, дату, участников и статус."),
    538: ("Утверждение автора о подозрении в дистилляции; обстоятельства не подтверждены.",
          "Найти оригинальное сообщение, документы и возможную позицию Anthropic; отличить подозрение от обвинения."),
    549: ("Дата исходной работы требует уточнения.",
          "Найти работу Anorak, проверить дату, условия бенчмарков, ускорение и отсутствие переобучения."),
    556: ("Применение ИИ предположительное.",
          "Найти отчёт об инциденте, проверить число серверов и организаций; установить доказательства применения ИИ."),
    579: ("Описание прямо оговаривает, что причинность не установлена.",
          "Найти исследование, проверить выборку, дизайн и статистическую связь; не подменять корреляцию причинностью."),
    594: ("Требуется проверить исходную работу, дату и экспериментальное подтверждение.",
          "Найти работу о B13Se, проверить объём поиска и отделить расчётный кандидат от подтверждённого сверхпроводника."),
    613: ("В описании отмечен возможный дубль математических достижений OpenAI.",
          "Найти научную работу и заявления участников; проверить роль модели и пересечения с архивом."),
    626: ("Описана отклонённая патентная заявка, действующего продукта нет.",
          "Найти патент и решение ведомства; проверить даты, статус и не выдавать патент за запуск продукта."),
    646: ("Сведения со слов автора, требуется независимое подтверждение.",
          "Найти исходное сообщение и доступные подтверждения платежей, сумму и роль агента."),
    648: ("В описании требуется уточнить роль генеративного ИИ.",
          "Найти официальный анонс Bandai Namco/Mnet, формат шоу, сроки и реальную роль ИИ."),
    662: ("Со слов автора; дата погранична.",
          "Найти оригинальную демонстрацию, дату, испытания DRS и вклад Claude."),
    663: ("Число агентов и иерархия сообщены самим автором.",
          "Найти оригинальное заявление, демонстрацию и уточнить, что считается агентом и реальной работой."),
    665: ("Стоимость и процесс сообщены автором; дата вне первоначального окна.",
          "Найти оригинал и готовый фильм, проверить дату, стоимость, подписки и вклад ИИ."),
    675: ("Со слов автора; статус игр неизвестен.",
          "Найти оригинальный проект, проверить происхождение игр и что именно восстановил Claude."),
    676: ("Заявленный рейтинг требует проверки.",
          "Найти репозиторий Chatarunga, методику оценки рейтинга, стоимость и вклад ИИ."),
    678: ("В описании заявлен запуск модели, независимой проверки нет.",
          "Найти оригинальный эксперимент, проверить размер, квантизацию, ресурсы Colab и условия запуска."),
    685: ("Статус MCP-коннектора требует проверки.",
          "Найти исходную демонстрацию, репозиторий или официальную документацию; отличить прототип от доступной интеграции."),
    701: ("В описании требуется первоисточник.",
          "Найти официальный анонс Tencent, дату, возможности и доступность Chatterfly."),
    723: ("Проект в работе, со слов автора.",
          "Найти оригинальный проект и его статус; проверить демонстрацию переноса и замену сервера."),
    756: ("Экспериментальная архитектура wtable-lm; готовые веса не представлены, заявленная замена весов требует проверки.",
          "Проверить архитектуру проекта, результаты испытаний, готовые веса, обоснованность замены значительной части весов таблицами и реальный вклад Gemini. Рассмотреть связь с №410."),
    764: ("Оригинальное сообщение Hacker News недоступно; намеренный саботаж не доказан.",
          "Найти оригинальное сообщение Hacker News, комментарии автора, историю проекта, технические доказательства и возможную реакцию OpenAI. Установить, что произошло, не выдавать обвинение за факт.")
}

INITIAL_IDS = {
    87: "n-6c125407b75651f5",
    102: "n-09d7bbde32dccb5e",
    117: "n-70e2db13922263ef",
    126: "n-dc0eca653e182ace",
    127: "n-c40b1f8c279a4e20",
    160: "n-32b37ac6f0f1162d",
    166: "n-201bb67fb5c534e7",
    176: "n-d70326574af2f61d",
    179: "n-f82f1ee6a6370b15",
    189: "n-b3dc26ac1c991fb8",
    200: "n-58fac6f176a3c475",
    248: "n-c1684ee960f7e3e3",
    379: "n-6610da14dd501ccc",
    495: "n-80d81a9d6dbf6dc1",
    538: "n-9d8ef44660a0fb71",
    549: "n-3dac9490ed39f049",
    556: "n-d5f3ce6a4d9a56a9",
    579: "n-de53a06b95fd4b91",
    594: "n-b582209a734afa3f",
    613: "n-ed828116a8a94542",
    626: "n-a70c5626e14b4e37",
    646: "n-3bf35be479130de8",
    648: "n-1ad33237563f49f3",
    662: "n-74e299a515043204",
    663: "n-02efb5dc6ada0c2d",
    665: "n-475b3d0c2acb66bc",
    675: "n-bd5069223ab03377",
    676: "n-7c03f4edc95b20a7",
    678: "n-39b3935330ef3123",
    685: "n-cd4cc2e3ea009477",
    701: "n-4ca26d0f240503ce",
    723: "n-9c951fcac068ad34",
    756: "n-b01ef78729701a43",
    764: "n-b9b7bee890a15259",
}

def empty():
    return {"schema_version":1, "cards":{}}

def load(root):
    p=root/PATH
    if not p.exists():
        return None
    if p.is_symlink(): raise ValueError("Unsafe verification registry")
    return json.loads(p.read_text(encoding="utf-8"))

def active(item, route):
    return bool(item and item["status"]=="queued" and route and
                route["lane"]=="hold" and route["decision"]=="manual" and not route.get("group"))

def text(value, minimum=12, maximum=4000):
    if not isinstance(value,str) or not minimum<=len(value.strip())<=maximum:
        raise ValueError("Verification needs substantive reason/task/result")
    return value.strip()

def pair(row):
    if not isinstance(row,dict) or type(row.get("sequence")) is not int or row["sequence"]<1:
        raise ValueError("Invalid verification sequence")
    import re
    if not isinstance(row.get("pool_id"),str) or not re.fullmatch(r"n-[0-9a-f]{16}",row["pool_id"]):
        raise ValueError("Invalid verification pool_id")
    return row["pool_id"],row["sequence"]

def sources(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=15:
        raise ValueError("At least one examined real source required")
    seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"url","finding"}:
            raise ValueError("Invalid source evidence fields")
        url=site_news_pool.canonical_url(row["url"])
        if url in seen: raise ValueError("Duplicate source")
        seen.add(url);text(row["finding"],8,1500)
    return rows

def proposal(row):
    if row.get("decision") not in DECISIONS: raise ValueError("Invalid verification decision")
    text(row.get("reason"));sources(row.get("sources"))
    if row["decision"]=="merge":
        if set(row.get("target",{}))!={"pool_id","sequence"}: raise ValueError("Explicit merge target required")
        pair(row["target"])
    elif "target" in row: raise ValueError("Unexpected merge target")

def fact_result(row):
    if row.get("conclusion") not in CONCLUSIONS:
        raise ValueError("Invalid factual conclusion")
    for key in ("facts", "corrections", "limitations", "questions"):
        text(row.get(key), 1)
    sources(row.get("sources"))
    duplicate = row.get("duplicate")
    if duplicate is not None:
        if not isinstance(duplicate, dict):
            raise ValueError("Invalid factual duplicate reference")
        if set(duplicate) == {"pool_id", "sequence"}:
            pair(duplicate)
        elif set(duplicate) == {"url"}:
            site_news_pool.canonical_url(duplicate["url"])
        else:
            raise ValueError("Duplicate requires exact pool identity or original URL")


def validate(doc,pool,routes):
    if doc is None: return
    if not isinstance(doc,dict) or set(doc)!={"schema_version","cards"} or doc["schema_version"]!=1 or not isinstance(doc["cards"],dict):
        raise ValueError("Invalid verification registry")
    by_id={i["id"]:i for i in pool["items"]}
    for rid,c in doc["cards"].items():
        if not isinstance(c,dict) or set(c)!={"pool_id","sequence","sent_at","enrolled_at","reason","task","revision","reservation","history","resolutions"}:
            raise ValueError("Invalid verification card")
        if pair(c)!=(rid,by_id.get(rid,{}).get("sequence")): raise ValueError("Verification card identity mismatch")
        text(c["reason"]);text(c["task"]);site_news_pool.utc_time(c["enrolled_at"])
        if c["sent_at"] is not None: site_news_pool.utc_time(c["sent_at"])
        if type(c["revision"]) is not int or c["revision"]<1: raise ValueError("Invalid verification revision")
        if not isinstance(c["history"],list) or not isinstance(c["resolutions"],list): raise ValueError("Invalid history")
        for record in c["history"]:
            if "conclusion" in record:
                if set(record) != FACT_FIELDS | {"checked_at", "revision", "request"}:
                    raise ValueError("Invalid factual history fields")
                fact_result(record)
                duplicate = record["duplicate"]
                if duplicate and "pool_id" in duplicate:
                    target_id, target_seq = pair(duplicate)
                    if target_id == rid or by_id.get(target_id, {}).get("sequence") != target_seq:
                        raise ValueError("Invalid factual duplicate identity")
            else:
                # Historical editorial proposals are retained verbatim, not treated as factual verdicts.
                proposal(record);text(record.get("result"))
            site_news_pool.utc_time(record["checked_at"])
        for record in c["resolutions"]:
            proposal(record);site_news_pool.utc_time(record["approved_at"])
        lock=c["reservation"]
        if lock is not None:
            if not active(by_id[rid],routes.get(rid)) or set(lock)!={"claim","claimed_at"}:
                raise ValueError("Verification reservation is no longer on a free hold")
            site_news_pool.utc_time(lock["claimed_at"])

def enroll(doc,item,now,reason,task,sent=True):
    rid=item["id"]
    if rid not in doc["cards"]:
        doc["cards"][rid]={"pool_id":rid,"sequence":item["sequence"],"sent_at":now if sent else None,
            "enrolled_at":now,"reason":text(reason),"task":text(task),"revision":1,
            "reservation":None,"history":[],"resolutions":[]}
    else:
        c=doc["cards"][rid]
        if c["reservation"]: raise ValueError("Verification is reserved")
        c.update(reason=text(reason),task=text(task),sent_at=now,revision=c["revision"]+1)
        # Retain every former attempt/decision; a new dispatch starts a new cycle.
    return doc["cards"][rid]

def pending(c):
    h=c["history"]; r=c["resolutions"]
    # All completed checks, including old manual results and unresolved factual
    # conclusions, wait for the sorter. A later approved manual route permits retry.
    return bool(h and (not r or h[-1]["revision"]>r[-1]["revision"]) and
        h[-1]["revision"]==c["revision"])

def is_free(item,route,protected):
    return active(item,route) and item["id"] not in protected

def request_shape(req):
    if not isinstance(req,dict) or type(req.get("schema_version")) is not int or req["schema_version"]!=1 or req.get("action") not in ACTIONS:
        raise ValueError("Invalid verification request")
    action=req["action"]; common={"schema_version","action","worker"}
    if action=="verification_bootstrap":
        if set(req)!=common|{"approval"} or req["worker"]!="hpii-morning-triage" or req["approval"]!=CHIEF: raise ValueError("Bootstrap requires explicit owner approval")
    elif action=="verification_send":
        if set(req)!=common|{"approval","items"} or req["worker"]!=OWNER or req["approval"]!=ADMIN or not isinstance(req["items"],list) or not 1<=len(req["items"])<=100:
            raise ValueError("Explicit owner assignment required")
        seen=set()
        for row in req["items"]:
            rid,seq=pair(row)
            if set(row)!={"pool_id","sequence","reason","task"} or rid in seen: raise ValueError("Invalid verification assignment")
            seen.add(rid);text(row["reason"]);text(row["task"])
    elif action=="verification_claim":
        if set(req) not in (common|{"count","mode"},common|{"count","mode","items"}) or req["worker"]!=WORKER or req["mode"] not in ("next","retry","exact") or type(req["count"]) is not int or not 1<=req["count"]<=10:
            raise ValueError("Invalid verification claim")
        if req["mode"]=="exact":
            if not isinstance(req.get("items"),list) or len(req["items"])!=1 or req["count"]!=1: raise ValueError("Exact claim requires one identity")
            if set(req["items"][0])!={"pool_id","sequence"}: raise ValueError("Invalid exact claim fields")
            pair(req["items"][0])
        elif "items" in req: raise ValueError("Unexpected claim items")
    else:
        expected=common|{"items"}|({"approval"} if action=="verification_approve" else set())
        if set(req)!=expected or (action=="verification_approve" and (req["worker"],req["approval"]) != (SORTER,CHIEF)) or (action!="verification_approve" and req["worker"]!=WORKER):
            raise ValueError("Invalid verification approval/worker")
        if not isinstance(req["items"],list) or not 1<=len(req["items"])<= (100 if action=="verification_approve" else 10):
            raise ValueError("Invalid verification batch")
        seen=set()
        for row in req["items"]:
            rid,seq=pair(row)
            if rid in seen or type(row.get("revision")) is not int or row["revision"]<1: raise ValueError("Duplicate or invalid verification revision")
            seen.add(rid)
            fields={"pool_id","sequence","revision"}
            if action=="verification_release":
                if set(row)!=fields|{"claim"}: raise ValueError("Invalid release fields")
            elif action=="verification_result":
                if set(row) != fields | {"claim"} | FACT_FIELDS: raise ValueError("Invalid factual result fields")
                fact_result(row)
            else:
                if set(row) not in (fields|{"decision","reason","sources"},fields|{"decision","reason","sources","target"}): raise ValueError("Explicit sorter decision required")
                proposal(row)
            if action in ("verification_result","verification_release") and (not isinstance(row.get("claim"),str) or not row["claim"]): raise ValueError("Missing reservation token")
    return req

def apply(doc,pool,routes_doc,req,*,root,protected,source,now=None):
    from scripts import triage_apply_requests as triage
    request_shape(req)
    doc=copy.deepcopy(doc if doc is not None else empty())
    pool=copy.deepcopy(pool); routes_doc=copy.deepcopy(routes_doc)
    by_id={i["id"]:i for i in pool["items"]}
    routes={r["pool_id"]:r for r in routes_doc["items"]}
    validate(doc,pool,routes)
    now=now or site_news_pool.stamp()
    summary={"applied":[],"unchanged":[],"skipped":[],"items":[]}
    action=req["action"]
    def skip(seq,reason): summary["skipped"].append({"sequence":seq,"reason":reason})
    def record(c):
        summary["applied"].append(c["sequence"])
        summary["items"].append(copy.deepcopy(c))
    if action=="verification_bootstrap":
        for rid,item in by_id.items():
            if not is_free(item,routes.get(rid),protected): continue
            if rid in doc["cards"]:
                summary["unchanged"].append(item["sequence"]);continue
            reason,task=INITIAL.get(item["sequence"] if INITIAL_IDS.get(item["sequence"])==rid else None,(UNKNOWN,
                "Первичная оценка: найти первоисточник, проверить событие, дату, ключевые утверждения и дубли."))
            record(enroll(doc,item,now,reason,task,sent=False))
    elif action=="verification_send":
        for row in req["items"]:
            rid,seq=pair(row);item=by_id.get(rid);route=routes.get(rid)
            c=doc["cards"].get(rid)
            if not item or item["sequence"]!=seq or item["status"]!="queued" or rid in protected or (c and (c["reservation"] or pending(c))):
                skip(seq,"not_free_verification");continue
            routes[rid]={"pool_id":rid,"sequence":seq,"decision":"manual","lane":"hold"}
            item["priority"]="normal"
            record(enroll(doc,item,now,row["reason"],row["task"]))
    elif action=="verification_claim":
        # One outstanding batch: recover it via receipt/registry, no double claim.
        locks=[c for c in doc["cards"].values() if c["reservation"]]
        if locks:
            summary["items"]=copy.deepcopy(locks)
            summary["unchanged"]=[c["sequence"] for c in locks]
            summary["work_in_progress"]=True
            return doc,pool,routes_doc,summary
        candidates=[]
        for c in doc["cards"].values():
            item=by_id[c["pool_id"]]
            if not is_free(item,routes.get(item["id"]),protected) or pending(c): continue
            last=c["history"][-1] if c["history"] else None
            if req["mode"]=="exact":
                if pair(req["items"][0])!=(c["pool_id"],c["sequence"]):continue
            else:
                if req["mode"]=="retry" and last is None:continue
                if last and site_news_pool.utc_time(now)-site_news_pool.utc_time(last["checked_at"])<dt.timedelta(hours=24):continue
            fresh=site_news_pool.utc_time(now)-site_news_pool.utc_time(item["added_at"])<=dt.timedelta(days=3)
            candidates.append((not(fresh and item["priority"]=="high"),last is not None,
                               last["checked_at"] if last else "",-item["sequence"],c))
        for *_,c in sorted(candidates,key=lambda x:x[:-1])[:req["count"]]:
            c["revision"]+=1
            c["reservation"]={"claim":source,"claimed_at":now}
            record(c)
    else:
        for row in req["items"]:
            rid,seq=pair(row);c=doc["cards"].get(rid);item=by_id.get(rid)
            if not c or c["sequence"]!=seq or not is_free(item,routes.get(rid),protected):
                skip(seq,"not_free_verification");continue
            if c["revision"]!=row["revision"]:
                skip(seq,"stale_verification_revision");continue
            if action in ("verification_result","verification_release"):
                if not c["reservation"] or c["reservation"]["claim"]!=row["claim"]:
                    skip(seq,"foreign_verification_reservation");continue
                c["revision"]+=1;c["reservation"]=None
                if action=="verification_result":
                    duplicate = row["duplicate"]
                    if duplicate and "pool_id" in duplicate:
                        target_id, target_seq = pair(duplicate)
                        if target_id == rid or by_id.get(target_id, {}).get("sequence") != target_seq:
                            # Reject the request atomically, retaining the original reservation.
                            raise ValueError("Invalid factual duplicate identity")
                    result={k:copy.deepcopy(row[k]) for k in FACT_FIELDS}
                    c["history"].append({**result,"checked_at":now,"revision":c["revision"],"request":source})
                record(c);continue
            if c["reservation"]:
                skip(seq,"verification_reserved");continue
            if not pending(c):
                skip(seq,"no_current_factual_result");continue
            choice={k:copy.deepcopy(v) for k,v in row.items() if k in ("decision","reason","sources","target")}
            dec=choice["decision"]
            if dec=="merge":
                target_id,target_seq=pair(choice["target"]);target=by_id.get(target_id);tr=routes.get(target_id)
                if (not target or target_id==rid or target["sequence"]!=target_seq or target["status"]!="queued"
                    or not tr or tr["lane"]!="long" or tr["decision"] not in ("full","hot","bomb","linked_primary")
                    or target_id in protected):
                    skip(seq,"merge_target_not_free_standalone");continue
                # Existing groups/managed collections are protected. A new pair is safe.
                group="verified_"+str(target_seq)+"_"+str(seq)
                if any(r.get("group")==group for r in routes.values()):
                    skip(seq,"merge_group_exists");continue
                routes[target_id]={**tr,"decision":"linked_primary","group":group,"group_primary":target_seq}
                routes[rid]={"pool_id":rid,"sequence":seq,"decision":"linked_secondary","lane":"hold","group":group,"group_primary":target_seq}
                if tr["decision"]=="hot":target["priority"]="high"
                if tr["decision"]=="bomb":target["priority"]="bomb"
            elif dec=="reject":
                item.update(status="rejected",closed_at=now)
                routes[rid]={"pool_id":rid,"sequence":seq,"decision":"reject_after_verification","lane":"hold"}
            elif dec!="manual":
                routes[rid]={"pool_id":rid,"sequence":seq,"decision":dec,"lane":triage.DECISION_LANE[dec]}
                item["priority"]=triage.OWNER_ROUTES[dec]
            c["revision"]+=1
            c["resolutions"].append({**choice,"approved_at":now,"revision":c["revision"],"request":source})
            record(c)
    if action in ("verification_approve","verification_send") and summary["applied"]:
        routes_doc["items"]=sorted(routes.values(),key=lambda x:x["sequence"])
        routes_doc.update(source=source,approved_date=now[:10],note="Explicitly approved sorter routing or quarantine assignment; no publication.")
    site_news_pool.validate(pool);editorial_routing.validate_document(routes_doc,pool)
    validate(doc,pool,routes)
    return doc,pool,routes_doc,summary
