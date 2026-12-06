import { describe, expect, it } from "vitest";

import {
  attendanceText,
  groupStatusText,
  groupValue,
  rsvpText,
} from "@/lib/meetups";
import type { GroupChallenge, Meetup } from "@/types/api";

const meetup: Meetup = {
  id: 1,
  title: "Rodaje",
  sport: "running",
  starts_at: "2026-12-13T08:30:00Z",
  place: "Parque",
  distance_m: null,
  pace: "",
  capacity: null,
  visibility: "followers",
  status: "scheduled",
  organizer: { user_id: 1, display_name: "Org", handle: "org" },
  is_organizer: false,
  my_status: null,
  going: 1,
  maybe: 0,
};

describe("quedadas", () => {
  it("cuando organizas o respondes entonces el texto de tu respuesta", () => {
    expect(rsvpText({ ...meetup, is_organizer: true })).toBe("Organizas tú");
    expect(rsvpText({ ...meetup, my_status: "maybe" })).toBe("Quizá vas");
    expect(rsvpText(meetup)).toBe("Sin responder");
  });
  it("cuando hay plazas entonces cuenta las libres", () => {
    expect(attendanceText(meetup)).toBe("1 va");
    expect(attendanceText({ ...meetup, going: 3, maybe: 2, capacity: 4 })).toBe(
      "3 van · 2 quizá · 1 plaza libre",
    );
    expect(attendanceText({ ...meetup, going: 4, capacity: 4 })).toBe(
      "4 van · completa",
    );
  });
});

describe("retos de grupo", () => {
  const g: GroupChallenge = {
    id: 1,
    name: "Diciembre",
    metric: "km",
    sport: "all",
    target: 500,
    total: 123.4,
    pct: 25,
    start_date: "2026-12-01",
    end_date: "2026-12-31",
    days_left: 5,
    status: "active",
    my_status: "joined",
    is_creator: true,
    members: 3,
  };
  it("cuando métrica entonces valor con unidad", () => {
    expect(groupValue("km", 123.45)).toBe("123,5 km");
    expect(groupValue("elevation", 8200)).toBe("8200 m");
    expect(groupValue("days", 12)).toBe("12 días");
  });
  it("cuando estado entonces texto", () => {
    expect(groupStatusText(g)).toBe("Quedan 5 días");
    expect(groupStatusText({ ...g, status: "achieved" })).toBe(
      "🎉 ¡Conseguido!",
    );
    expect(groupStatusText({ ...g, status: "failed", pct: 80 })).toBe(
      "Terminado al 80 %",
    );
    expect(groupStatusText({ ...g, my_status: "invited" })).toBe(
      "Te han invitado",
    );
  });
});
