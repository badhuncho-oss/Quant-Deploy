/**
 * /api/config — in-memory API key management.
 *
 * The frontend posts keys here once; all subsequent broker/data proxy
 * requests read from this module-level store. Keys from Replit Secrets
 * (ALPACA_API_KEY / ALPACA_SECRET_KEY) are pre-loaded at startup and
 * take lower priority than keys saved via POST /api/config.
 */
import { Router, type IRouter } from "express";

export interface AlpacaKeys {
  apiKey:    string;
  secretKey: string;
  paper:     boolean;
  baseUrl:   string;   // override; empty = use paper/live default
}

let _keys: AlpacaKeys | null = null;

// Pre-load from environment if present
const _envKey    = process.env["ALPACA_API_KEY"];
const _envSecret = process.env["ALPACA_SECRET_KEY"];
if (_envKey && _envSecret) {
  const paper = (process.env["ALPACA_PAPER"] ?? "true").toLowerCase() !== "false";
  _keys = {
    apiKey:    _envKey,
    secretKey: _envSecret,
    paper,
    baseUrl:   "",
  };
}

export function getKeys(): AlpacaKeys | null {
  return _keys;
}

export function brokerBaseUrl(): string {
  if (_keys?.baseUrl) return _keys.baseUrl;
  return _keys?.paper === false
    ? "https://api.alpaca.markets"
    : "https://paper-api.alpaca.markets";
}

export const DATA_BASE_URL = "https://data.alpaca.markets";

const router: IRouter = Router();

/** POST /api/config — save keys for this server session */
router.post("/config", (req, res) => {
  const { apiKey, secretKey, paper = true, baseUrl = "" } = req.body ?? {};

  if (!apiKey || !secretKey) {
    res.status(400).json({ error: "apiKey and secretKey are required" });
    return;
  }

  _keys = {
    apiKey:    String(apiKey).trim(),
    secretKey: String(secretKey).trim(),
    paper:     paper !== false && paper !== "false",
    baseUrl:   String(baseUrl ?? "").trim(),
  };

  res.json({ ok: true, paper: _keys.paper });
});

/** GET /api/config/status — does the server have keys? */
router.get("/config/status", (_req, res) => {
  res.json({
    hasKeys: _keys !== null,
    paper:   _keys?.paper ?? null,
    source:  _envKey ? "env" : "runtime",
  });
});

export default router;
