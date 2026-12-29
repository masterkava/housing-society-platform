import { floorOrder } from "@hsp/domain";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { type Unit, useSocietyId } from "../app/api";
import { m } from "../i18n";

/** The building as it stands: the top floor first, and each flat a window that opens the flat. */
export function Facade({ units, look }: { units: Unit[]; look?: (unit: Unit) => { name: string; label: string } }) {
  const societyId = useSocietyId();
  return (
    <Storeys
      rows={byFloor(units).map(([floor, flats]) => ({
        floor,
        flats: flats.map((unit) => (
          <Link
            key={unit.id}
            to="/s/$societyId/flats/$unitId"
            params={{ societyId, unitId: unit.id }}
            className={`window ${look?.(unit).name ?? ""}`}
            title={look?.(unit).label}
          >
            {unit.label}
          </Link>
        )),
      }))}
    />
  );
}

export function Storeys({ rows }: { rows: { floor: string | null; flats: ReactNode[] }[] }) {
  return (
    <ol className="facade">
      {rows.map(({ floor, flats }) => (
        <li key={floor ?? ""}>
          <span className="floor">{floorName(floor)}</span>
          <div>{flats}</div>
        </li>
      ))}
    </ol>
  );
}

export function byFloor(units: Unit[]): [string | null, Unit[]][] {
  const floors = Map.groupBy(units, (unit) => unit.floor_label);
  return [...floors].sort(([a], [b]) => floorOrder(b) - floorOrder(a));
}

const floorName = (floor: string | null) =>
  floor === null ? m.buildings.noFloor : /^\d/.test(floor) ? `${m.buildings.floor} ${floor}` : floor;
