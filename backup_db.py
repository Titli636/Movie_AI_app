import shutil
from datetime import datetime
from pathlib import Path

src = Path('data/movie_preferences.db')
if not src.exists():
    print('No DB found at data/movie_preferences.db')
    raise SystemExit(1)

backup_dir = Path('data/backups')
backup_dir.mkdir(parents=True, exist_ok=True)
dst = backup_dir / f"movie_preferences_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
shutil.copy2(src, dst)
print(f'Backup created: {dst}')
