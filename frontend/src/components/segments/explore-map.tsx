"use client";

import "leaflet/dist/leaflet.css";

import type { LatLngBounds, LatLngTuple } from "leaflet";
import { useEffect, useRef } from "react";
import {
  MapContainer,
  Polyline,
  TileLayer,
  Tooltip,
  useMapEvents,
} from "react-leaflet";

import type { SegmentItem } from "@/types/api";

type Bbox = [number, number, number, number];

function toBbox(b: LatLngBounds): Bbox {
  return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()];
}

/** Avisa de la zona visible al moverse (y al cargar), para pedir los tramos de esa zona. */
function BoundsWatcher({ onChange }: { onChange: (b: Bbox) => void }) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const map = useMapEvents({
    moveend: () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => onChange(toBbox(map.getBounds())), 300);
    },
  });
  useEffect(() => {
    onChange(toBbox(map.getBounds()));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al montar
  }, []);
  return null;
}

/**
 * Mapa para explorar tramos: dibuja los de la zona visible y avisa al moverse. Al tocar uno, `onPick`.
 * Se importa con next/dynamic (Leaflet necesita `window`).
 */
export default function ExploreMap({
  center,
  segments,
  selected,
  onBounds,
  onPick,
}: {
  center: LatLngTuple;
  segments: SegmentItem[];
  selected: number | null;
  onBounds: (b: Bbox) => void;
  onPick: (id: number) => void;
}) {
  return (
    <MapContainer
      center={center}
      zoom={13}
      scrollWheelZoom
      className="h-72 w-full rounded-lg md:h-[28rem]"
      attributionControl
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <BoundsWatcher onChange={onBounds} />
      {segments.map((s) => (
        <Polyline
          key={s.id}
          positions={s.polyline}
          eventHandlers={{ click: () => onPick(s.id) }}
          pathOptions={{
            color: s.id === selected ? "#d9480f" : "#2e6db4",
            weight: s.id === selected ? 7 : 5,
            opacity: 0.9,
          }}
        >
          <Tooltip sticky>{s.name}</Tooltip>
        </Polyline>
      ))}
    </MapContainer>
  );
}
