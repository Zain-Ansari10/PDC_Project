import { useEffect, useRef, useState } from "react"

import { wsUrl } from "./client"
import type { WsMessage } from "./types"

export type FeedStatus = "connecting" | "open" | "closed"

/**
 * Subscribe to the dispatcher's /ws feed. Reconnects automatically (the dispatcher may be
 * restarted during a demo). `onMessage` may change between renders without reconnecting.
 */
export function useLiveFeed(topics: string[], onMessage: (msg: WsMessage) => void): FeedStatus {
  const [status, setStatus] = useState<FeedStatus>("connecting")
  const handler = useRef(onMessage)
  const key = topics.join(",")

  useEffect(() => {
    handler.current = onMessage
  })

  useEffect(() => {
    let ws: WebSocket | null = null
    let stopped = false
    let retryTimer: ReturnType<typeof setTimeout> | undefined

    const connect = () => {
      ws = new WebSocket(wsUrl(key ? key.split(",") : []))
      ws.onopen = () => setStatus("open")
      ws.onmessage = (e) => {
        try {
          handler.current(JSON.parse(e.data) as WsMessage)
        } catch (err) {
          console.error("bad websocket message", err)
        }
      }
      ws.onclose = () => {
        if (stopped) return
        setStatus("closed")
        retryTimer = setTimeout(connect, 1500)
      }
      ws.onerror = () => ws?.close()
    }

    connect()
    return () => {
      stopped = true
      clearTimeout(retryTimer)
      ws?.close()
    }
  }, [key])

  return status
}
