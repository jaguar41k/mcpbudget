// Loopback-only deterministic fixture replay entrypoint for isolated
// @cyanheads/federal-regulations-mcp-server benchmarking inside --network=none containers.
// Serves frozen read-only JSON fixtures from /fixtures on 127.0.0.1:<ephemeral>
// and spawns the pinned MCP server over stdio with FEDERAL_REGISTER_BASE_URL pointed
// strictly at loopback.

import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import process from 'node:process';

const FIXTURES_DIR = process.env.REPLAY_FIXTURES_DIR || '/fixtures';
const FAULT_MODE = process.env.REPLAY_FAULT || 'none';
const SERVER_ENTRY =
  process.env.MCP_SERVER_ENTRY ||
  '/app/node_modules/@cyanheads/federal-regulations-mcp-server/dist/index.js';

function loadJson(filename) {
  return JSON.parse(readFileSync(`${FIXTURES_DIR}/${filename}`, 'utf8'));
}

const rawPublicInspection = loadJson('public-inspection-current.json');
const rawOpenComments = loadJson('open-comments.json');
const rawAgencies = loadJson('agencies.json');

function applyFault(payload, kind) {
  if (FAULT_MODE === 'none') {
    return JSON.stringify(payload);
  }
  const clone = structuredClone(payload);
  if (FAULT_MODE === 'missing' && Array.isArray(clone.results) && clone.results.length > 1) {
    // Drop the final record so completeness fails on both paginated and single-call runs.
    clone.results.pop();
    if (typeof clone.count === 'number') {
      clone.count = clone.results.length;
    }
  } else if (
    FAULT_MODE === 'duplicate' &&
    Array.isArray(clone.results) &&
    clone.results.length > 100
  ) {
    // Replace index 100 (first row of page 2 at per_page=100) with a copy of index 0
    // so both cross-page pagination and single-call large responses contain a duplicate ID.
    if (kind === 'public_inspection') {
      clone.results[100] = structuredClone(clone.results[0]);
    } else if (kind === 'open_comments') {
      // Upstream listOpenComments deduplicates raw API responses by document_number in a Map,
      // so a duplicate raw document_number collapses the output count (completeness failure).
      clone.results[100] = structuredClone(clone.results[0]);
    }
  }
  return JSON.stringify(clone);
}

const piBody = applyFault(rawPublicInspection, 'public_inspection');
const ocBody = applyFault(rawOpenComments, 'open_comments');
const agBody = JSON.stringify(rawAgencies);

const server = createServer((req, res) => {
  const url = new URL(req.url || '/', 'http://127.0.0.1');
  res.setHeader('content-type', 'application/json; charset=utf-8');
  if (url.pathname === '/api/v1/public-inspection-documents/current.json') {
    res.writeHead(200);
    res.end(piBody);
    return;
  }
  if (url.pathname === '/api/v1/documents.json') {
    res.writeHead(200);
    res.end(ocBody);
    return;
  }
  if (url.pathname === '/api/v1/agencies.json') {
    res.writeHead(200);
    res.end(agBody);
    return;
  }
  res.writeHead(404);
  res.end(JSON.stringify({ error: 'unexpected_replay_path', path: url.pathname }));
});

server.listen(0, '127.0.0.1', () => {
  const addr = server.address();
  if (!addr || typeof addr === 'string') {
    process.exit(2);
  }
  const baseUrl = `http://127.0.0.1:${addr.port}/api/v1`;
  const child = spawn(process.execPath, [SERVER_ENTRY], {
    stdio: ['inherit', 'inherit', 'ignore'],
    env: {
      ...process.env,
      NODE_ENV: 'production',
      MCP_TRANSPORT_TYPE: 'stdio',
      MCP_LOG_LEVEL: 'fatal',
      FEDERAL_REGISTER_BASE_URL: baseUrl,
      ECFR_BASE_URL: `http://127.0.0.1:${addr.port}/ecfr`,
      REGULATIONS_GOV_BASE_URL: `http://127.0.0.1:${addr.port}/reg-gov`,
      REGULATIONS_CLAMP_LIMITS: 'true',
      REGULATIONS_RESOLVE_AGENCIES: 'false',
      HOME: '/tmp',
      LOGS_DIR: '/tmp',
      ECFR_MIRROR_PATH: '/tmp/ecfr-mirror.sqlite',
    },
  });

  const shutdown = (sig) => {
    child.kill(sig);
    server.close(() => process.exit(0));
  };
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));

  child.on('exit', (code, signal) => {
    server.close(() => {
      if (signal) {
        process.kill(process.pid, signal);
      } else {
        process.exit(code ?? 0);
      }
    });
  });
});
