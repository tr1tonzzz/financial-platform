import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get, post } from "../api";
import type { Job } from "../types";

/** Khôi phục và theo dõi tác vụ máy chủ, không khởi động lại tác vụ khi đổi tab.
 * Hai workspace chỉ khác khóa lưu và cách cập nhật dữ liệu khi tác vụ kết thúc.
 */
export function useJob(
  storageKey: string,
  onSettled: (job: Job) => void,
  enabled = true,
) {
  const [job, setJob] = useState<Job | null>(null);
  const [starting, setStarting] = useState(false);
  const [restoring, setRestoring] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const callback = useRef(onSettled);
  const notified = useRef<string | null>(null);
  const creating = useRef(false);
  callback.current = onSettled;

  const receive = useCallback(
    (value: Job) => {
      setJob(value);
      setRetry(0);
      setError("");
      if (value.status === "running") {
        sessionStorage.setItem(storageKey, value.id);
      } else {
        sessionStorage.removeItem(storageKey);
        if (notified.current !== value.id) {
          notified.current = value.id;
          callback.current(value);
        }
      }
    },
    [storageKey],
  );

  useEffect(() => {
    if (!enabled) {
      setRestoring(false);
      return;
    }
    const id = sessionStorage.getItem(storageKey);
    setRestoring(Boolean(id));
    if (!id) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let attempt = 0;
    async function restore() {
      try {
        const value = await get<Job>(`/jobs/${id}`, controller.signal);
        if (!controller.signal.aborted) {
          receive(value);
          setRestoring(false);
        }
      } catch (e) {
        if (controller.signal.aborted) return;
        if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
          sessionStorage.removeItem(storageKey);
          setRestoring(false);
          return;
        }
        // Giữ ID và thử lại khi mất mạng; chưa cho tạo tác vụ trùng lúc khôi phục.
        setError((e as Error).message);
        timer = setTimeout(restore, Math.min(2000 * ++attempt, 10000));
      }
    }
    void restore();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [storageKey, receive, enabled]);

  useEffect(() => {
    if (!enabled || job?.status !== "running") return;
    const controller = new AbortController();
    const timer = window.setTimeout(
      () => {
        get<Job>(`/jobs/${job.id}`, controller.signal)
          .then((value) => {
            if (!controller.signal.aborted) receive(value);
          })
          .catch((e: Error) => {
            if (!controller.signal.aborted) {
              setError(e.message);
              if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
                sessionStorage.removeItem(storageKey);
                setJob(null);
                return;
              }
              setRetry((attempt) => attempt + 1);
            }
          });
      },
      Math.min(2000 * (retry + 1), 10000),
    );
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [job, retry, receive, enabled, storageKey]);

  async function start(payload: unknown, path = "/jobs") {
    if (!enabled || creating.current || restoring || job?.status === "running")
      return;
    creating.current = true;
    setStarting(true);
    setError("");
    try {
      receive(await post<Job>(path, payload));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      creating.current = false;
      setStarting(false);
    }
  }

  return {
    job,
    starting,
    busy: restoring || starting || job?.status === "running",
    error,
    start,
  };
}
