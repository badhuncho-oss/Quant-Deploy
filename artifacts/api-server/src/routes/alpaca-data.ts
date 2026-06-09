/**
 * /api/data/* — transparent proxy to Alpaca Market Data API.
 *
 * Routes the following paths used by the frontend:
 *   GET /api/data/v2/stocks/:symbol/bars          → stock historical bars
 *   GET /api/data/v2/stocks/bars/latest           → stock latest bars
 *   GET /api/data/v1beta3/crypto/us/bars          → crypto historical bars
 *   GET /api/data/v1beta3/crypto/us/latest/bars   → crypto latest bars
 *   GET /api/data/v1beta3/crypto/us/snapshots     → crypto snapshots
 *   GET /api/data/v1beta3/crypto/us/quotes/latest → crypto latest quotes
 *
 * Auth is injected server-side. Keys are never sent to the browser.
 */
import { Router, type IRouter, type Request, type Response } from "express";
import { getKeys, DATA_BASE_URL } from "./config.js";
import { logger } from "../lib/logger.js";

const router: IRouter = Router();

async function proxyData(req: Request, res: Response): Promise<void> {
  const keys = getKeys();
  if (!keys) {
    res.status(503).json({
      error: "Alpaca keys not configured. Open ⚙️ SETTINGS, enter your API keys, and click SAVE.",
    });
    return;
  }

  // Strip the leading /data prefix — keep the rest verbatim including query string
  const upstreamPath = req.originalUrl.replace(/^\/api\/data/, "");
  const url          = `${DATA_BASE_URL}${upstreamPath}`;

  const headers: Record<string, string> = {
    "APCA-API-KEY-ID":     keys.apiKey,
    "APCA-API-SECRET-KEY": keys.secretKey,
    Accept:                "application/json",
  };

  try {
    const upstream = await fetch(url, { method: "GET", headers });
    const text     = await upstream.text();

    res.status(upstream.status);
    res.setHeader("Content-Type", "application/json");
    res.send(text || "{}");
  } catch (err: any) {
    logger.error({ err, url }, "Data proxy error");
    res.status(502).json({ error: "Data proxy error", detail: String(err?.message ?? err) });
  }
}

// Express 5 / path-to-regexp v8 wildcard syntax
router.get("/data{/*path}", proxyData);

export default router;
