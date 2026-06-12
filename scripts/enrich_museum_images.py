#!/usr/bin/env python3
"""
박물관 리스트.json의 각 미술관/박물관에 대해
Wikidata에서 이미지 URL(P18)을 조회해 image_url 필드를 추가하는 스크립트

사용법:
  python3 scripts/enrich_museum_images.py
  python3 scripts/enrich_museum_images.py --dry-run   # JSON 파일 덮어쓰기 없이 결과만 출력
"""

import argparse
import json
import logging
import time
from pathlib import Path
from urllib.parse import quote

import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("EnrichMuseumImages")

JSON_PATH = Path(__file__).parent.parent / "박물관 리스트.json"

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
HEADERS = {"User-Agent": "artmap-museum-image-enricher/1.0 (https://github.com/Meridian153/artmap_DB)"}


def _wikidata_image_url(filename: str) -> str:
    """Wikimedia Commons 파일명 → 전체 URL 변환"""
    if not filename:
        return ""
    if filename.startswith("http"):
        return filename
    encoded = quote(filename.replace(" ", "_"), safe="")
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{encoded}"


def search_entity(session: requests.Session, name: str, limit: int = 5) -> list[dict]:
    """wbsearchentities로 Wikidata 엔티티 검색"""
    resp = session.get(
        WIKIDATA_API,
        params={
            "action": "wbsearchentities",
            "search": name,
            "language": "en",
            "type": "item",
            "limit": limit,
            "format": "json",
        },
        headers=HEADERS,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json().get("search", [])


def get_entity(session: requests.Session, qid: str) -> dict:
    """wbgetentities로 엔티티 상세 정보 조회"""
    resp = session.get(
        WIKIDATA_API,
        params={
            "action": "wbgetentities",
            "ids": qid,
            "props": "claims",
            "format": "json",
        },
        headers=HEADERS,
        timeout=30,
    )
    resp.raise_for_status()
    entities = resp.json().get("entities", {})
    return entities.get(qid, {})


def get_museum_image(session: requests.Session, museum_name: str) -> tuple[str, str]:
    """
    박물관 이름으로 Wikidata 검색 후 P18 이미지 URL 반환.
    Returns (qid, image_url)
    """
    # 1) 이름으로 QID 검색
    results = search_entity(session, museum_name)
    if not results:
        logger.warning(f"  검색 결과 없음: {museum_name}")
        return "", ""

    qid = results[0].get("id", "")
    label = results[0].get("label", "")
    if not qid:
        return "", ""

    logger.info(f"  QID: {qid} ({label})")

    # 2) 엔티티 상세 조회 → P18 추출
    time.sleep(0.3)
    entity = get_entity(session, qid)
    claims = entity.get("claims", {})
    p18_claims = claims.get("P18", [])

    if not p18_claims:
        logger.warning(f"  P18 이미지 없음: {museum_name} ({qid})")
        return qid, ""

    try:
        filename = p18_claims[0]["mainsnak"]["datavalue"]["value"]
        image_url = _wikidata_image_url(filename)
        return qid, image_url
    except (KeyError, IndexError, TypeError):
        logger.warning(f"  P18 파싱 실패: {museum_name} ({qid})")
        return qid, ""


def main():
    parser = argparse.ArgumentParser(description="박물관 리스트에 Wikidata 이미지 URL 추가")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="결과를 출력만 하고 JSON 파일에 저장하지 않음",
    )
    args = parser.parse_args()

    with open(JSON_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    total = len(data["museums"])
    found = 0

    with requests.Session() as session:
        for i, entry in enumerate(data["museums"], 1):
            name = entry["museum"]
            logger.info(f"[{i}/{total}] {name}")

            try:
                qid, image_url = get_museum_image(session, name)
            except requests.RequestException as e:
                logger.error(f"  요청 실패: {e}")
                image_url = ""

            entry["image_url"] = image_url

            if image_url:
                logger.info(f"  ✓ {image_url}")
                found += 1
            else:
                logger.info(f"  ✗ 이미지 없음")

            time.sleep(0.5)

    logger.info(f"\n=== 완료: {found}/{total} 미술관 이미지 추출 ===")

    if args.dry_run:
        logger.info("Dry-run 모드: JSON 저장 건너뜀")
        for entry in data["museums"]:
            print(f"  {entry['museum']}: {entry.get('image_url', '')}")
        return

    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    logger.info(f"저장 완료: {JSON_PATH}")


if __name__ == "__main__":
    main()
