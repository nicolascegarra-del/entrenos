"use client";

import "leaflet/dist/leaflet.css";

import type { LatLngTuple } from "leaflet";
import {
  CircleMarker,
  MapContainer,
  Polyline,
  TileLayer,
  useMapEvents,
} from "react-leaflet";

const MADRID: LatLngTuple = [40.4168, -3.7038];

function ClickToPick({ onPick }: { onPick: (p: LatLngTuple) => void }) {
  useMapEvents({ click: (e) => onPick([e.latlng.lat, e.latlng.lng]) });
  return null;
}

/**
 * Mapa de una quedada: punto de encuentro (y recorrido, si lo hay). Con `onPick`, un toque en el
 * mapa elige el punto. Se importa con next/dynamic (Leaflet necesita `window`).
 */
export default function MeetupMap({
  point,
  route,
  onPick,
  className = "h-56 w-full rounded-lg md:h-72",
}: {
  point: LatLngTuple | null;
  route?: LatLngTuple[] | null;
  onPick?: (p: LatLngTuple) => void;
  className?: string;
}) {
  const hasRoute = !!route && route.length > 1;
  return (
    <MapContainer
      {...(hasRoute
        ? { bounds: route, boundsOptions: { padding: [20, 20] } }
        : { center: point ?? MADRID, zoom: point ? 15 : 11 })}
      scrollWheelZoom={false}
      className={className}
      attributionControl
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {hasRoute && (
        <Polyline
          positions={route}
          pathOptions={{ color: "#2E6DB4", weight: 5, opacity: 0.9 }}
        />
      )}
      {point && (
        <CircleMarker
          center={point}
          radius={9}
          pathOptions={{ color: "#fff", fillColor: "#051937", fillOpacity: 1 }}
        />
      )}
      {onPick && <ClickToPick onPick={onPick} />}
    </MapContainer>
  );
}
