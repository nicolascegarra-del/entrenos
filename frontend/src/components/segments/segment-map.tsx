"use client";

import "leaflet/dist/leaflet.css";

import type { LatLngTuple } from "leaflet";
import { useEffect, useState } from "react";
import {
  CircleMarker,
  MapContainer,
  Polyline,
  TileLayer,
  useMap,
} from "react-leaflet";

/** Color de un token CSS (Leaflet necesita el valor, no la variable). */
function useCssColor(name: string, fallback: string) {
  const [color, setColor] = useState(fallback);
  useEffect(() => {
    const v = getComputedStyle(document.documentElement)
      .getPropertyValue(name)
      .trim();
    if (v) setColor(v);
  }, [name]);
  return color;
}

/** Reencuadra el mapa cuando cambia lo que se resalta (al mover los extremos del tramo). */
function FitTo({ points }: { points: LatLngTuple[] }) {
  const map = useMap();
  const key = points.length
    ? `${points[0]}|${points[points.length - 1]}|${points.length}`
    : "";
  useEffect(() => {
    if (points.length > 1) map.fitBounds(points, { padding: [20, 20] });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al cambiar el tramo
  }, [key, map]);
  return null;
}

/**
 * Tramo resaltado sobre el recorrido completo (si se da `track`), con inicio (verde) y fin (navy).
 * Se importa con next/dynamic (Leaflet necesita `window`).
 */
export default function SegmentMap({
  segment,
  track,
  className = "h-64 w-full rounded-lg md:h-80",
  follow = false,
}: {
  segment: LatLngTuple[];
  track?: LatLngTuple[];
  className?: string;
  /** Reencuadrar al tramo cada vez que cambia (editor). */
  follow?: boolean;
}) {
  const accent = useCssColor("--chart-2", "#d9480f");
  const base = track && track.length > 1 ? track : segment;
  if (base.length < 2) return null;
  return (
    <MapContainer
      bounds={segment.length > 1 ? segment : base}
      boundsOptions={{ padding: [20, 20] }}
      scrollWheelZoom={false}
      className={className}
      attributionControl
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {track && track.length > 1 && (
        <Polyline
          positions={track}
          pathOptions={{ color: "#6b7280", weight: 3, opacity: 0.6 }}
        />
      )}
      {segment.length > 1 && (
        <>
          <Polyline
            positions={segment}
            pathOptions={{ color: accent, weight: 6, opacity: 0.95 }}
          />
          <CircleMarker
            center={segment[0]}
            radius={7}
            pathOptions={{
              color: "#fff",
              fillColor: "#0e9f6e",
              fillOpacity: 1,
            }}
          />
          <CircleMarker
            center={segment[segment.length - 1]}
            radius={7}
            pathOptions={{
              color: "#fff",
              fillColor: "#051937",
              fillOpacity: 1,
            }}
          />
        </>
      )}
      {follow && <FitTo points={segment} />}
    </MapContainer>
  );
}
