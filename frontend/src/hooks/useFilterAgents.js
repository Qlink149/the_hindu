import { useEffect, useState } from "react";
import { agentsAPI } from "../lib/api";

/**
 * Per-expo agents for viewing filters (Dashboard, AI Calling). Unlike
 * useCallingAgents, this includes past expos that can no longer be dialed.
 */
export function useFilterAgents() {
  const [agents, setAgents] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    agentsAPI
      .listFilters()
      .then((res) => {
        if (!cancelled) setAgents(Array.isArray(res.data) ? res.data : []);
      })
      .catch(() => {
        if (!cancelled) setAgents([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return { agents, loading };
}
