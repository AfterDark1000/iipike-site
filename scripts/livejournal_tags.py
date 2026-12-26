"""Deterministic LJ tags from approved editorial metadata and the site registry."""
import json
import re
import subprocess

TOPICS = {
    'agents': 'ИИ-агенты', 'ai-in-russia': 'ИИ в России', 'apps': 'Приложения и сервисы',
    'audio': 'Голос и звук', 'business': 'ИИ в бизнесе', 'crypto': 'Криптовалюты и блокчейн',
    'cybersecurity': 'Кибербезопасность', 'development': 'Программирование',
    'education': 'Образование и ИИ', 'engineering': 'Роботы и инженерия',
    'entertainment': 'Кино / музыка / игры', 'finance': 'Деньги и инвестиции',
    'health': 'Медицина', 'images': 'Генерация изображений', 'infrastructure': 'Инфраструктура ИИ',
    'models': 'Модели ИИ', 'safety': 'Безопасность ИИ', 'science': 'Наука',
    'search': 'Поиск', 'society': 'Законы и общество', 'video': 'Генерация видео',
}
RUBRICS = {'skynet': 'Скайнет', 'what-are-you-doing': 'ИИ ты чего творишь',
           'quotes': 'Громко сказано', 'made-with-ai': 'Сделано с ИИ'}
OLD = {'искусственный интеллект', 'нейросети', 'хпии'}


def values(data, key):
    raw = data.get(key, [])
    return [v for v in raw if isinstance(v, str)] if isinstance(raw, list) else []


def valid_name(name):
    return isinstance(name, str) and 0 < len(name.strip()) <= 40 and not re.search(r'[,<>\x00-\x1f\x7f]', name)


def registry_names(registry, kind):
    rows = registry.get(kind, []) if isinstance(registry, dict) else []
    if not isinstance(rows, list):
        return {}
    return {r['key']: r['name'].strip() for r in rows if isinstance(r, dict)
            and isinstance(r.get('key'), str) and valid_name(r.get('name'))}


def article_tags(data, registry=None):
    tags = []
    def add(name):
        if valid_name(name) and name.casefold() not in {v.casefold() for v in tags} and len(tags) < 6:
            tags.append(name)
    title = str(data.get('title', ''))
    series = re.match(r'^нейросети\s+(дня|недели)\b', title, re.I)
    topics = [TOPICS[k] for k in values(data, 'topics') if k in TOPICS]
    if series:
        add('Нейросети ' + series.group(1).lower())
    else:
        add(RUBRICS.get(data.get('rubric')))
        for kind in ('companies', 'products'):
            names = registry_names(registry, kind)
            candidates = [names[k] for k in values(data, kind) if k in names]
            if candidates:
                # Prefer the explicitly named headline entity; otherwise preserve editorial order.
                named = [n for n in candidates if re.search(r'(?<!\w)' + re.escape(n) + r'(?!\w)', title, re.I)]
                add((named or candidates)[0])
    for topic in topics:
        add(topic)
    # Never invent missing metadata or pad with generic tags.
    return ', '.join(tags)


def load_registry(snapshot):
    try:
        data = json.loads(snapshot.read('data/entity_registry.json', 4_000_000))
        if not isinstance(data, dict) or data.get('schema_version') != 1:
            raise ValueError('Invalid registry schema')
        return data
    except (ValueError, KeyError, OSError, TimeoutError, subprocess.TimeoutExpired):
        print('LJ_TAG_REGISTRY_UNAVAILABLE: topics only')
        return {}


def tag_set(value):
    if not isinstance(value, str):
        return set()
    return {v.strip().casefold() for v in value.split(',') if v.strip()}
