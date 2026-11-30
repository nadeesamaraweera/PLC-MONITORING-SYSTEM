import { useEffect, useState } from "react";
import { API } from "../config";

/* All machines at once (name, connected, last values) - used by the dropdown and the Overview page.
   Returns [] while the backend is not reachable. */
export function useMachines() {
  const [machines, setMachines] = useState([]);

  useEffect(() => {
    let alive = true;
    const load = () =>
      fetch(`${API}/overview`)
        .then((r) => r.json())
        .then((list) => { if (alive) setMachines(list); })
        .catch(() => { if (alive) setMachines([]); });
    load();
    const t = setInterval(load, 2000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  return machines;
}