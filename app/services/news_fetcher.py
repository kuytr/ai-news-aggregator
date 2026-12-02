"""
services/news_fetcher.py - News Fetching Service
"""

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

import feedparser
import requests
from sqlalchemy.orm import Session

from app.config import settings
from app.models.article import Article
from app.services.sentiment_service import analyze_sentiment, extract_keywords
from app.services.summarizer_service import summarize_article
from app.services.ranking_service import compute_rank_score

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# CATEGORY RULES
# An article is saved ONLY if it matches a category's own keywords.
# Keywords are matched as whole words (so "mi" no longer matches
# inside "admission"). Edit these lists to tune what each tab collects.
# ------------------------------------------------------------------
CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    # IPL: only unambiguous IPL terms (no player names, no "mi"/"dc"/"gt")
    "IPL": [
        "ipl", "iplt20", "indian premier league",
        "chennai super kings", "csk",
        "mumbai indians",
        "royal challengers", "rcb",
        "kolkata knight riders", "kkr",
        "sunrisers hyderabad", "srh",
        "delhi capitals",
        "punjab kings", "pbks",
        "rajasthan royals",
        "lucknow super giants", "lsg",
        "gujarat titans",
        "ipl auction", "orange cap", "purple cap",
    ],
    "Cricket": [
        "cricket", "cricketer", "bcci", "icc", "test match", "test series",
        "test cricket", "odi", "t20", "t20i", "ranji", "ashes",
        "wicket", "innings", "batter", "batsman", "bowler", "bowling",
        "pacer", "spinner", "lbw", "powerplay", "batting", "toss", "stumps", "world test championship",
        "wtc", "champions trophy", "t20 world cup",
        "virat kohli", "rohit sharma", "ms dhoni", "sachin tendulkar",
        "jasprit bumrah", "bumrah", "shubman gill", "yashasvi jaiswal",
        "ravindra jadeja", "ravichandran ashwin", "rishabh pant", "siraj",
        "akash deep", "team india", "ben stokes", "joe root", "steve smith",
        "pat cummins", "babar azam", "kane williamson", "jos buttler",
    ],
    "Sports": [
        "kabaddi", "pro kabaddi", "kho kho", "indian super league",
        "badminton", "pv sindhu", "wrestling", "boxing", "neeraj chopra",
        "javelin", "hockey", "football", "soccer", "fifa", "premier league",
        "la liga", "bundesliga", "champions league", "tennis", "wimbledon",
        "us open", "french open", "grand slam", "atp", "wta", "formula 1",
        "f1", "grand prix", "nba", "basketball", "nfl", "olympics",
        "asian games", "commonwealth games", "athlete", "athletics",
        "medal", "chess", "grandmaster", "mls", "lionel messi", "ronaldo",
    ],
    "India": [
        "india", "indian", "delhi", "mumbai", "bengaluru", "bangalore",
        "chennai", "kolkata", "hyderabad", "pune", "isro", "rupee",
        "rbi", "sebi", "infosys", "wipro",
    ],
    "Politics": [
        "politics", "political", "election", "elections", "modi", "bjp",
        "congress", "parliament", "lok sabha", "rajya sabha",
        "chief minister", "prime minister", "minister", "supreme court",
        "assembly election", "cbi", "trump", "white house",
        "senate", "democrat", "republican", "constitution",
    ],
    "AI": [
        "artificial intelligence", "machine learning", "deep learning",
        "neural network", "openai", "chatgpt", "llm", "gpt", "claude",
        "gemini", "anthropic", "ai model", "generative ai", "ai agent",
        "robotics", "natural language", "computer vision", "data science",
        "ai",
    ],
    "Technology": [
        "software", "hardware", "tech", "technology", "smartphone",
        "iphone", "macbook", "android", "google", "apple inc", "microsoft", "5g", "jio",
        "airtel", "cybersecurity", "blockchain", "cloud computing",
        "semiconductor", "electric vehicle", "gadget", "laptop", "upi",
        "fintech", "startup", "startups", "samsung", "tesla",
    ],
    "Business": [
        "business", "economy", "economic", "stocks", "stock market",
        "sensex", "nifty", "bse", "nse", "gdp", "inflation", "budget",
        "finance", "investment", "investor", "ipo", "unicorn", "tata",
        "reliance", "adani", "mahindra", "bajaj", "revenue", "profit",
        "merger", "acquisition", "share price", "earnings", "banking", "central bank", "hdfc bank", "sbi", "icici",
    ],
    "World": [
        "ukraine", "russia", "china", "united nations", "nato", "g20",
        "sanctions", "gaza", "israel", "diplomacy", "bilateral",
        "foreign minister", "european union", "middle east", "warfare", "airstrike", "missile",
        "ceasefire", "united states", "britain", "japan", "pakistan",
    ],
    "Science": [
        "science", "scientist", "scientists", "nasa", "outer space", "space agency", "spacex", "space station",
        "chandrayaan", "gaganyaan", "satellite", "physics", "biology",
        "chemistry", "astronomy", "climate change", "environment",
        "pollution", "telescope", "space mission", "moon mission", "mars mission",
    ],
    "Health": [
        "health", "medicine", "medical", "hospital", "disease", "vaccine",
        "aiims", "icmr", "covid", "drug", "treatment", "mental health",
        "cancer", "diabetes", "nutrition", "fitness", "surgery",
        "ayurveda", "doctor", "doctors", "patients",
    ],
    "Entertainment": [
        "bollywood", "movie", "movies", "film", "films", "actor", "actress",
        "shah rukh khan", "salman khan", "deepika", "ranveer", "music",
        "song", "album", "ott", "netflix", "amazon prime", "hotstar",
        "disney", "filmfare", "oscar", "oscars", "tv show", "web series",
        "streaming", "concert", "celebrity", "gaming", "video game",
        "gta", "streamer", "box office",
    ],
}

# Score multiplier used only when choosing between categories.
# IPL wins over Cricket; broad categories (India/World) lose ties.
CATEGORY_WEIGHT: Dict[str, float] = {
    "IPL": 2.0,
    "India": 0.5,
    "World": 0.5,
}

# Order used to break exact ties (most specific first).
CATEGORY_PRIORITY: List[str] = [
    "IPL", "Cricket", "Sports", "AI", "Science", "Health", "Entertainment",
    "Technology", "Business", "Politics", "India", "World",
]

TITLE_POINTS = 3     # keyword found in the title
CONTENT_POINTS = 1   # keyword found only in the article text
MIN_SCORE = 2        # a title hit, or 2 different text hits, is enough

# Short team codes that are only safe when written in CAPITALS,
# e.g. "MI's struggles" counts, but "mi" inside "admission" never does.
CASE_SENSITIVE_KEYWORDS: Dict[str, List[str]] = {
    "IPL": ["MI", "GT", "RR"],
}

# Pre-compiled whole-word patterns (plural "s" allowed).
_CATEGORY_PATTERNS: Dict[str, List["re.Pattern[str]"]] = {
    category: [
        re.compile(r"\b" + re.escape(kw) + r"(?:s|es)?\b", re.IGNORECASE)
        for kw in keywords
    ]
    for category, keywords in CATEGORY_KEYWORDS.items()
}
for _category, _codes in CASE_SENSITIVE_KEYWORDS.items():
    _CATEGORY_PATTERNS[_category].extend(
        re.compile(r"\b" + re.escape(code) + r"\b") for code in _codes
    )


def _generate_content_hash(title: str, url: str) -> str:
    content = f"{title.lower().strip()}{url.lower().strip()}"
    return hashlib.sha256(content.encode()).hexdigest()


def _auto_categorize(title: str, content: str, source: str = "") -> Optional[str]:
    """
    Return the best matching category, or None if the article does not
    match any category (in which case it is NOT saved).
    The feed/source name is intentionally ignored: an IPL feed can
    contain unrelated stories.
    """
    title = title or ""
    content = content or ""
    scores: Dict[str, int] = {}

    for category, patterns in _CATEGORY_PATTERNS.items():
        score = 0
        for pattern in patterns:
            if pattern.search(title):
                score += TITLE_POINTS
            elif pattern.search(content):
                score += CONTENT_POINTS
        if score >= MIN_SCORE:
            scores[category] = score

    if not scores:
        return None

    def rank(category: str):
        weighted = scores[category] * CATEGORY_WEIGHT.get(category, 1.0)
        return (weighted, -CATEGORY_PRIORITY.index(category))

    return max(scores, key=rank)


def _clean_html(text: str) -> str:
    clean = re.compile('<.*?>')
    return re.sub(clean, '', text or '').strip()


def _parse_date(date_str: Any) -> Optional[datetime]:
    if not date_str:
        return None
    try:
        if isinstance(date_str, datetime):
            if date_str.tzinfo is None:
                return date_str.replace(tzinfo=timezone.utc)
            return date_str
        from dateutil import parser
        dt = parser.parse(str(date_str))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _save_article(db: Session, article_data: dict) -> Optional[Article]:
    url = article_data.get("url", "").strip()
    title = article_data.get("title", "").strip()

    if not url or not title:
        return None

    content_hash = _generate_content_hash(title, url)

    existing = db.query(Article).filter(
        (Article.url == url) | (Article.content_hash == content_hash)
    ).first()

    if existing:
        logger.debug(f"Duplicate skipped: {title[:60]}")
        return None

    content = article_data.get("content", "") or ""
    source = article_data.get("source", "")
    # Decide the category from the article text itself. If it does not
    # match any category, skip it (do not save).
    category = _auto_categorize(title, content, source)
    if category is None:
        logger.info(f"Skipped (no matching category): {title[:60]}")
        return None
    summary = summarize_article(title, content)
    sentiment_text = f"{title} {content}"
    sentiment, sentiment_score = analyze_sentiment(sentiment_text)
    keywords = extract_keywords(sentiment_text)

    article = Article(
        title=title,
        url=url,
        content=content[:10000],
        summary=summary,
        image_url=article_data.get("image_url"),
        source=source,
        author=article_data.get("author"),
        category=category,
        published_at=_parse_date(article_data.get("published_at")),
        sentiment=sentiment,
        sentiment_score=sentiment_score,
        keywords=",".join(keywords),
        content_hash=content_hash,
        view_count=0,
    )

    article.rank_score = compute_rank_score(article)
    db.add(article)
    db.commit()
    db.refresh(article)
    logger.info(f"Saved: {title[:60]} [{category}]")
    return article


def fetch_from_rss(db: Session) -> int:
    saved_count = 0
    feed_urls = settings.get_rss_feed_list()

    for feed_url in feed_urls:
        try:
            logger.info(f"Fetching RSS: {feed_url}")
            feed = feedparser.parse(feed_url)
            source_name = feed.feed.get("title", feed_url.split("/")[2])

            for entry in feed.entries[:30]:
                image_url = None
                if hasattr(entry, "media_content") and entry.media_content:
                    image_url = entry.media_content[0].get("url")
                elif hasattr(entry, "media_thumbnail") and entry.media_thumbnail:
                    image_url = entry.media_thumbnail[0].get("url")

                content = ""
                if hasattr(entry, "content") and entry.content:
                    content = _clean_html(entry.content[0].get("value", ""))
                elif hasattr(entry, "summary"):
                    content = _clean_html(entry.summary)

                article_data = {
                    "title": _clean_html(entry.get("title", "")),
                    "url": entry.get("link", ""),
                    "content": content,
                    "source": source_name,
                    "author": entry.get("author", ""),
                    "published_at": entry.get("published", entry.get("updated")),
                    "image_url": image_url,
                }

                result = _save_article(db, article_data)
                if result:
                    saved_count += 1

        except Exception as e:
            logger.error(f"RSS fetch failed for {feed_url}: {e}")
            continue

    logger.info(f"RSS fetch complete. Saved {saved_count} new articles.")
    return saved_count


def fetch_from_newsapi(db: Session) -> int:
    if not settings.newsapi_key:
        logger.warning("NewsAPI key not configured. Skipping.")
        return 0

    saved_count = 0

    # ── IPL specific topics (Highest Priority) ──
    ipl_topics = [
        "IPL 2025 match",
        "IPL 2026 cricket",
        "Indian Premier League",
        "IPL points table",
        "IPL auction",
        "CSK Chennai Super Kings",
        "MI Mumbai Indians IPL",
        "RCB Royal Challengers IPL",
        "KKR Kolkata Knight Riders",
        "SRH Sunrisers Hyderabad IPL",
        "DC Delhi Capitals IPL",
        "RR Rajasthan Royals IPL",
        "LSG Lucknow Super Giants",
        "GT Gujarat Titans IPL",
        "PBKS Punjab Kings IPL",
        "Virat Kohli IPL",
        "Rohit Sharma IPL",
        "MS Dhoni IPL",
        "Hardik Pandya IPL",
        "IPL orange cap purple cap",
    ]

    for topic in ipl_topics:
        try:
            response = requests.get(
                "https://newsapi.org/v2/everything",
                params={
                    "apiKey": settings.newsapi_key,
                    "q": topic,
                    "language": "en",
                    "sortBy": "publishedAt",
                    "pageSize": 15,
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            for item in data.get("articles", []):
                if item.get("title") == "[Removed]":
                    continue
                article_data = {
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "content": item.get("content") or item.get("description") or "",
                    "source": item.get("source", {}).get("name", "NewsAPI"),
                    "author": item.get("author", ""),
                    "published_at": item.get("publishedAt"),
                    "image_url": item.get("urlToImage"),
                    "category": "IPL",
                }
                result = _save_article(db, article_data)
                if result:
                    saved_count += 1

        except Exception as e:
            logger.error(f"NewsAPI IPL fetch failed for '{topic}': {e}")
            continue

    # ── Cricket topics ──
    cricket_topics = [
        "India cricket team match",
        "BCCI cricket India",
        "ICC cricket world cup",
        "Test cricket India",
        "T20 cricket India",
        "Virat Kohli cricket",
        "Rohit Sharma cricket",
        "Jasprit Bumrah cricket",
        "cricket ashes England Australia",
        "cricket champions trophy",
        "world test championship",
    ]

    for topic in cricket_topics:
        try:
            response = requests.get(
                "https://newsapi.org/v2/everything",
                params={
                    "apiKey": settings.newsapi_key,
                    "q": topic,
                    "language": "en",
                    "sortBy": "publishedAt",
                    "pageSize": 10,
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            for item in data.get("articles", []):
                if item.get("title") == "[Removed]":
                    continue
                article_data = {
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "content": item.get("content") or item.get("description") or "",
                    "source": item.get("source", {}).get("name", "NewsAPI"),
                    "author": item.get("author", ""),
                    "published_at": item.get("publishedAt"),
                    "image_url": item.get("urlToImage"),
                    "category": "Cricket",
                }
                result = _save_article(db, article_data)
                if result:
                    saved_count += 1

        except Exception as e:
            logger.error(f"NewsAPI cricket fetch failed for '{topic}': {e}")
            continue

    # ── Other Indian topics ──
    indian_topics = [
        "India sports kabaddi football",
        "India politics Modi parliament",
        "India AI technology startup",
        "India business economy Sensex",
        "India ISRO space science",
        "India entertainment Bollywood",
    ]

    for topic in indian_topics:
        try:
            response = requests.get(
                "https://newsapi.org/v2/everything",
                params={
                    "apiKey": settings.newsapi_key,
                    "q": topic,
                    "language": "en",
                    "sortBy": "publishedAt",
                    "pageSize": 10,
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            for item in data.get("articles", []):
                if item.get("title") == "[Removed]":
                    continue
                article_data = {
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "content": item.get("content") or item.get("description") or "",
                    "source": item.get("source", {}).get("name", "NewsAPI"),
                    "author": item.get("author", ""),
                    "published_at": item.get("publishedAt"),
                    "image_url": item.get("urlToImage"),
                }
                result = _save_article(db, article_data)
                if result:
                    saved_count += 1

        except Exception as e:
            logger.error(f"NewsAPI topic fetch failed for '{topic}': {e}")
            continue

    # ── International categories (Secondary) ──
    for cat in ["sports", "technology", "science", "health", "business"]:
        try:
            response = requests.get(
                "https://newsapi.org/v2/top-headlines",
                params={
                    "apiKey": settings.newsapi_key,
                    "category": cat,
                    "language": "en",
                    "pageSize": 5,
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            for item in data.get("articles", []):
                if item.get("title") == "[Removed]":
                    continue
                article_data = {
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "content": item.get("content") or item.get("description") or "",
                    "source": item.get("source", {}).get("name", "NewsAPI"),
                    "author": item.get("author", ""),
                    "published_at": item.get("publishedAt"),
                    "image_url": item.get("urlToImage"),
                    "category": cat.capitalize(),
                }
                result = _save_article(db, article_data)
                if result:
                    saved_count += 1

        except Exception as e:
            logger.error(f"NewsAPI category fetch failed for '{cat}': {e}")
            continue

    logger.info(f"NewsAPI fetch complete. Saved {saved_count} new articles.")
    return saved_count


def fetch_all_news(db: Session) -> int:
    logger.info("Starting news fetch cycle...")
    total = 0
    total += fetch_from_rss(db)
    total += fetch_from_newsapi(db)
    logger.info(f"News fetch complete. Total new articles: {total}")
    return total