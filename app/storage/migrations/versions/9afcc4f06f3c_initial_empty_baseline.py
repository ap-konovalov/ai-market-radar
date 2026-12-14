"""Создаёт начальную структуру пустой базы данных."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa



revision: str = '9afcc4f06f3c'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Создаёт начальную пустую структуру базы данных."""
    
    pass
    


def downgrade() -> None:
    """Удаляет начальную структуру базы данных."""
    
    pass
    
