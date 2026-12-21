#!/usr/bin/env node
import { Up4Pay } from './index.js';
import { Payments } from './payments.js';

const { UP4PAY_TOKEN, UP4PAY_BASE_URL, UP4PAY_DB, UP4PAY_SCOPE } = process.env;
if (!UP4PAY_BASE_URL) throw new Error('Defina UP4PAY_BASE_URL');
const api = new Up4Pay(UP4PAY_TOKEN, UP4PAY_BASE_URL);
await new Payments(api, UP4PAY_DB, UP4PAY_SCOPE).run();
