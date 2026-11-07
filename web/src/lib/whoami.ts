// The signed-in user, fetched once per page load and shared. The last known name is kept in
// localStorage so the greeting and status line paint at once on the next load.
import { useEffect, useState } from "react";
import { setCacheOwner } from "./stream";

const KEY = "whoami:v1";
let pending: Promise<string> | null = null;

function cached(): string {
  try {
    return localStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

function load(): Promise<string> {
  pending ??= fetch("/api/whoami")
    .then((r) => (r.ok ? r.json() : null))
    .then((u: { username: string; name: string } | null) => {
      if (!u) return cached();
      setCacheOwner(u.username);
      try {
        localStorage.setItem(KEY, u.name);
      } catch {
        /* storage unavailable */
      }
      return u.name;
    })
    .catch(() => cached());
  return pending;
}

export function useWhoami(): string {
  const [name, setName] = useState(cached);
  useEffect(() => {
    let alive = true;
    load().then((n) => alive && setName(n));
    return () => {
      alive = false;
    };
  }, []);
  return name;
}
