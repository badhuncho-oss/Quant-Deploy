/**
 * /api/broker/* — transparent proxy to Alpaca Trading API v2.
 *
 * All HTTP methods are forwarded. Auth headers are injected server-side
 * so credentials are never exposed to the browser.
 *
 * Alpaca base URLs:
 *   Paper: https://paper-api.alpaca.markets/v2
 *   Live:  https://api.alpaca.markets/v2
 */
import { Router, type IRouter, type Request, type Response } from "express";
import { getKeys, brokerBaseUrl } from "./config.js";
import { logger } from "../lib/logger.js";

const router: IRouter = Router();

async function proxyBroker(req: Request, res: Response): Promise<void> {
  const keys = getKeys();
  if (!keys) {
    res.status(503).json({
      error: "Alpaca keys not configured. Open ⚙️ SETTINGS, enter your API keys, and click SAVE.",
    });
    return;
  }

  // req.path = "/broker/clock" → strip "/broker/" → "clock"
  const targetPath = req.path.replace(/^\/broker\/?/, "");
  const base       = brokerBaseUrl();
  const qs         = req.url.includes("?") ? "?" + req.url.split("?")[1] : "";
  const url        = `${base}/v2/${targetPath}${qs}`;

  const headers: Record<string, string> = {
    "APCA-API-KEY-ID":     keys.apiKey,
    "APCA-API-SECRET-KEY": keys.secretKey,
    "Content-Type":        "application/json",
    Accept:                "application/json",
  };

  const init: RequestInit = {
    method:  req.method,
    headers,
  };

  if (req.method !== "GET" && req.method !== "DELETE" && req.body) {
    init.body = JSON.stringify(req.body);
  }

  try {
    const upstream = await fetch(url, init);
    const text     = await upstream.text();

    res.status(upstream.status);
    res.setHeader("Content-Type", "application/json");

    if (text) {
      res.send(text);
    } else {
      res.end();
    }
  } catch (err: any) {
    logger.error({ err, url }, "Broker proxy error");
    res.status(502).json({ error: "Broker proxy error", detail: String(err?.message ?? err) });
  }
}

// Catch all broker routes (Express 5 / path-to-regexp v8 syntax)
router.all("/broker{/*path}", proxyBroker);

export default router;
