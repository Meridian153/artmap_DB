#!/usr/bin/env python3
"""
박물관 리스트.json의 image_url을 Institution 테이블의 image_url 컬럼에 업데이트하는 스크립트

매칭 전략:
  1. name_en 완전 일치 (exact match)
  2. 완전 일치 실패 시 ilike 부분 일치 (fuzzy fallback)

사용법:
  python3 scripts/update_institution_images.py
  python3 scripts/update_institution_images.py --dry-run
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))

from sqlalchemy import select

from src.reception.domain.institution.institution import Institution
from src.shared_kernel.infra.database.connection import get_session, initialize_database
from src.shared_kernel.infra.log.logger import setup_logger

logger = setup_logger("UpdateInstitutionImages")

JSON_PATH = Path(__file__).parent.parent / "박물관 리스트.json"


def load_image_map() -> dict[str, str]:
    """JSON에서 {museum_name: image_url} 딕셔너리 반환"""
    with open(JSON_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {
        entry["museum"]: entry.get("image_url", "")
        for entry in data["museums"]
        if entry.get("image_url")
    }


def main():
    parser = argparse.ArgumentParser(description="Institution 테이블 image_url 업데이트")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="DB 변경 없이 매칭 결과만 출력",
    )
    args = parser.parse_args()

    initialize_database()
    image_map = load_image_map()
    logger.info(f"JSON에서 {len(image_map)}개 기관 이미지 로드 완료")

    updated = 0
    skipped = 0
    not_found = 0

    with get_session() as session:
        institutions = list(
            session.execute(select(Institution)).scalars().all()
        )
        logger.info(f"DB에서 {len(institutions)}개 기관 조회")

        for inst in institutions:
            # 1) 완전 일치
            image_url = image_map.get(inst.name_en)

            # 2) 완전 일치 실패 시 부분 일치 fallback
            if not image_url:
                for json_name, url in image_map.items():
                    if (
                        inst.name_en.lower() in json_name.lower()
                        or json_name.lower() in inst.name_en.lower()
                    ):
                        image_url = url
                        logger.info(f"  [fuzzy] '{inst.name_en}' ← '{json_name}'")
                        break

            if not image_url:
                not_found += 1
                continue

            if inst.image_url:
                logger.info(f"  [skip] '{inst.name_en}' — 이미 image_url 존재")
                skipped += 1
                continue

            if args.dry_run:
                logger.info(f"  [dry-run] '{inst.name_en}' → {image_url}")
                updated += 1
                continue

            inst.image_url = image_url
            logger.info(f"  ✓ '{inst.name_en}' → {image_url}")
            updated += 1

        if args.dry_run:
            logger.info("\nDry-run 모드: DB 변경 없음")

    logger.info("\n=== 완료 ===")
    logger.info(f"업데이트: {updated}개")
    logger.info(f"스킵 (기존 값 있음): {skipped}개")
    logger.info(f"매칭 없음: {not_found}개")


if __name__ == "__main__":
    main()
