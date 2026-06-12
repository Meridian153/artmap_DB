import os
import time
import logging
import re
from typing import List, Tuple
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
import cloudinary
import cloudinary.uploader

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("migration_error.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 환경변수 로드 (.env 파일이 artmap-DB 디렉토리에 있다고 가정)
load_dotenv()

# Cloudinary 설정
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME", ""),
    api_key=os.getenv("CLOUDINARY_API_KEY", ""),
    api_secret=os.getenv("CLOUDINARY_API_SECRET", "")
)

def generate_slug(text: str) -> str:
    """문자열을 URL-safe한 슬러그로 변환합니다 (소문자화, 특수문자 제거, 공백은 하이픈으로)."""
    if not text:
        return "unknown"
    # 소문자 변환
    text = text.lower()
    # 영숫자와 공백, 하이픈만 남기고 제거
    text = re.sub(r'[^a-z0-9\s-]', '', text)
    # 공백을 하이픈으로 변경
    text = re.sub(r'[\s-]+', '-', text)
    return text.strip('-')

# 데이터베이스 연결 설정
def get_db_engine():
    db_user = os.getenv("DB_USER", "postgres")
    db_password = os.getenv("DB_PASSWORD", "artmap123")
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_name = os.getenv("DB_NAME", "artmap")
    
    db_url = f"postgresql+psycopg2://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"
    return create_engine(db_url)

def check_cloudinary_config():
    if not os.getenv("CLOUDINARY_CLOUD_NAME"):
        logger.error("Cloudinary 설정이 .env에 없습니다.")
        return False
    return True

def run_migration(batch_size: int = 50, limit: int = None):
    """
    배치 단위로 DB에서 이미지를 가져와 Cloudinary로 업로드하고 DB를 업데이트합니다.
    """
    if not check_cloudinary_config():
        return

    engine = get_db_engine()
    total_processed = 0
    total_success = 0
    total_failed = 0

    logger.info("마이그레이션 작업을 시작합니다...")

    try:
        with engine.begin() as conn:
            # 먼저 cloudinary_url 컬럼이 존재하는지 확인하고, 없다면 생성합니다.
            conn.execute(text("ALTER TABLE artworks ADD COLUMN IF NOT EXISTS cloudinary_url VARCHAR;"))
            logger.info("cloudinary_url 컬럼 확인/생성 완료.")

        while True:
            if limit and total_processed >= limit:
                break
                
            current_batch_size = min(batch_size, limit - total_processed) if limit else batch_size

            with engine.connect() as conn:
                # JOIN 쿼리: artworks, artwork_artist 매핑 테이블, artists 테이블을 연결하여 영문 작가명과 작품명을 가져옴
                # 만약 매핑 테이블이나 작가 정보가 없으면 artist_name은 NULL 처리 (unknown 폴더로 들어감)
                query = text("""
                    SELECT 
                        aw.id, 
                        aw.image_url,
                        aw.title_en,
                        ar.name_en AS artist_name
                    FROM artworks aw
                    LEFT JOIN artwork_artists aa ON aw.id = aa.artwork_id
                    LEFT JOIN artists ar ON aa.artist_id = ar.id
                    WHERE aw.image_url IS NOT NULL 
                      AND aw.cloudinary_url IS NULL 
                    LIMIT :batch_size
                """)
                result = conn.execute(query, {"batch_size": current_batch_size})
                artworks: List[Tuple] = result.fetchall()

            if not artworks:
                logger.info("더 이상 마이그레이션할 데이터가 없습니다.")
                break

            logger.info(f"데이터 {len(artworks)}건을 가져왔습니다. 처리 중...")

            for artwork in artworks:
                artwork_id = str(artwork[0])
                original_url = artwork[1]
                title_en = artwork[2] or "untitled"
                artist_name = artwork[3] or "unknown-artist"
                
                try:
                    # 슬러그 생성 및 ID 조합
                    artist_slug = generate_slug(artist_name)
                    title_slug = generate_slug(title_en)
                    short_id = artwork_id.split('-')[0] if '-' in artwork_id else artwork_id[:8]
                    
                    target_folder = f"artworks/{artist_slug}"
                    target_public_id = f"{title_slug}_{short_id}"

                    # Cloudinary 업로드 (명시적 폴더 및 public_id 지정)
                    upload_result = cloudinary.uploader.upload(
                        original_url,
                        folder=target_folder,
                        public_id=target_public_id,
                        overwrite=True # 동일 public_id 존재 시 덮어쓰기 허용 여부
                    )
                    
                    secure_url = upload_result.get("secure_url")
                    
                    with engine.begin() as conn:
                        update_query = text("""
                            UPDATE artworks 
                            SET cloudinary_url = :cloudinary_url 
                            WHERE id = :id
                        """)
                        # uuid 타입을 파라미터로 넘길 때 문자열로 매핑됨을 가정합니다.
                        conn.execute(update_query, {
                            "cloudinary_url": secure_url,
                            "id": artwork[0] 
                        })
                    
                    logger.info(f"성공: [{artist_slug}] {title_slug} -> {secure_url}")
                    total_success += 1
                    
                except Exception as e:
                    logger.error(f"실패: artwork_id={artwork_id}, url={original_url}, error={str(e)}")
                    total_failed += 1
                
                total_processed += 1
                
                time.sleep(0.5)
                
            logger.info(f"현재까지 진행 상황: 처리={total_processed}, 성공={total_success}, 실패={total_failed}")

    except SQLAlchemyError as e:
        logger.error(f"데이터베이스 연결/쿼리 오류: {str(e)}")
    except Exception as e:
        logger.error(f"예상치 못한 오류 발생: {str(e)}")
    
    logger.info("=== 마이그레이션 작업 요약 ===")
    logger.info(f"총 처리 건수: {total_processed}")
    logger.info(f"성공: {total_success}")
    logger.info(f"실패: {total_failed} (migration_error.log 확인 요망)")

if __name__ == "__main__":
    # 소규모 테스트 시 limit 파라미터 활용 (예: limit=5)
    # 전체 마이그레이션 시 파라미터 없이 호출: run_migration()
    logger.info("소규모 테스트(5건)를 시작합니다.")
    run_migration(batch_size=5, limit=5)
    
    # 만약 위 테스트가 정상 작동한다면 아래 코드를 주석 해제하고 다시 실행하세요.
    # logger.info("전체 마이그레이션을 시작합니다.")
    # run_migration(batch_size=50)
