import { chromium } from 'playwright'
import { existsSync } from 'node:fs'
export const launch = () => chromium.launch({executablePath: [process.env.DOCS_BROWSER, 'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(p=>p && existsSync(p))})
