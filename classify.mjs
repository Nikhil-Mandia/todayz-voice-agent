import { understand } from '../frontend/src/assistant/parser.js';
import fs from 'fs';

const body = JSON.parse(fs.readFileSync(0, 'utf8') || '{}');
const found = understand(body.text || '', {});
process.stdout.write(JSON.stringify({
  intent: found.intent,
  entities: found.entities || {},
  reply_key: found.replyKey || `assistant.${found.intent}`,
}));
