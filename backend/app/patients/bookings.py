"""What a patient may see: only appointments that were booked with their number and PIN.

Never search by phone number or name here. Anyone can know those, so neither of them proves
whose appointment it is.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Appointment

MAX_APPOINTMENTS = 200


async def list_for_patient(session: AsyncSession, patient_id: int) -> list[Appointment]:
    """The newest appointments of one patient, latest first."""
    async with session.begin():
        found = await session.scalars(
            select(Appointment)
            .where(Appointment.patient_id == patient_id)
            .order_by(Appointment.start_time.desc(), Appointment.id)
            .limit(MAX_APPOINTMENTS)
        )
        return list(found)
