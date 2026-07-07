// ============================================================
// THE MORNING WATCH — Daily Newsletter Automation
// Runs Mon–Fri at 8:45 AM
// Searches Gmail for today's prayer gathering summary,
// generates an HTML newsletter, saves to Google Drive.
// ============================================================

// ---------- CONFIGURATION ----------
const EMAIL_SUBJECT = "Meeting assets for 7:00 AM Prayer Gathering are ready!";
const DRIVE_FOLDER_NAME = "Morning Watch";
// -----------------------------------

function runMorningWatch() {
  const today = new Date();
  const dayOfWeek = today.getDay(); // 0 = Sun, 6 = Sat

  // Skip weekends (safety check in case trigger misfires)
  if (dayOfWeek === 0 || dayOfWeek === 6) {
    Logger.log("Weekend — skipping.");
    return;
  }

  const dateStr = formatDate(today);           // e.g. "2026-03-23"
  const datePretty = formatDatePretty(today);  // e.g. "Monday, March 23, 2026"
  const fileName = `The Morning Watch ${dateStr}`;

  // Search Gmail for today's email
  const query = `subject:"${EMAIL_SUBJECT}" after:${getGmailDateStr(today)} before:${getGmailDateStr(addDays(today, 1))}`;
  const threads = GmailApp.search(query, 0, 5);

  if (!threads || threads.length === 0) {
    Logger.log(`No email found for ${dateStr}. Newsletter not generated.`);
    return;
  }

  // Get the most recent matching message
  const message = threads[0].getMessages()[0];
  const emailBody = message.getBody(); // HTML body

  // Extract structured content from email
  const content = extractContent(emailBody);

  // Build the newsletter HTML
  const html = buildNewsletter(datePretty, content);

  // Save to Google Drive
  const folder = getOrCreateFolder(DRIVE_FOLDER_NAME);
  
  // Overwrite if file already exists for today
  const existingFiles = folder.getFilesByName(fileName + ".html");
  while (existingFiles.hasNext()) {
    existingFiles.next().setTrashed(true);
  }

  folder.createFile(fileName + ".html", html, MimeType.HTML);
  Logger.log(`✅ Newsletter saved: ${fileName}.html`);
}


// ============================================================
// CONTENT EXTRACTION
// Pulls key sections from the email HTML body
// ============================================================

function extractContent(htmlBody) {
  // Strip all HTML tags to get plain text for parsing
  const plain = htmlBody
    .replace(/<style[^>]*>[\s\S]*?<\/style>/gi, "")
    .replace(/<script[^>]*>[\s\S]*?<\/script>/gi, "")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<\/p>/gi, "\n")
    .replace(/<\/li>/gi, "\n")
    .replace(/<\/tr>/gi, "\n")
    .replace(/<[^>]+>/g, "")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/\r\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();

  const lines = plain.split("\n").map(l => l.trim()).filter(l => l.length > 0);

  // Section detection — looks for keywords in the email content
  const sections = {
    sermon: [],
    testimonies: [],
    prayerRequests: [],
    members: [],
    other: []
  };

  let currentSection = "other";

  for (const line of lines) {
    const lower = line.toLowerCase();

    if (lower.includes("sermon") || lower.includes("message") || lower.includes("scripture") || lower.includes("topic")) {
      currentSection = "sermon";
    } else if (lower.includes("testimon")) {
      currentSection = "testimonies";
    } else if (lower.includes("prayer request") || lower.includes("pray for")) {
      currentSection = "prayerRequests";
    } else if (lower.includes("attendance") || lower.includes("present") || lower.includes("member")) {
      currentSection = "members";
    }

    sections[currentSection].push(line);
  }

  return {
    raw: plain,
    sermon: sections.sermon.join("\n"),
    testimonies: sections.testimonies.join("\n"),
    prayerRequests: sections.prayerRequests.join("\n"),
    members: sections.members.join("\n"),
    other: sections.other.join("\n")
  };
}


// ============================================================
// HTML NEWSLETTER BUILDER
// Fixed template — no redesign, no iteration
// ============================================================

function buildNewsletter(datePretty, content) {
  // Determine day label for masthead
  const dayLabel = datePretty.split(",")[0]; // e.g. "Monday"

  // Build section blocks — only render if content exists
  const sermonBlock = content.sermon
    ? `<div class="section">
        <div class="section-label">Sermon</div>
        <div class="section-body">${nl2br(content.sermon)}</div>
       </div>`
    : "";

  const testimoniesBlock = content.testimonies
    ? `<div class="section">
        <div class="section-label">Testimonies</div>
        <div class="section-body">${nl2br(content.testimonies)}</div>
       </div>`
    : "";

  const prayerBlock = content.prayerRequests
    ? `<div class="section">
        <div class="section-label">Prayer Requests</div>
        <div class="section-body">${nl2br(content.prayerRequests)}</div>
       </div>`
    : "";

  const membersBlock = content.members
    ? `<div class="section">
        <div class="section-label">Attendance</div>
        <div class="section-body">${nl2br(content.members)}</div>
       </div>`
    : "";

  // Fallback — if no sections parsed, show full plain text
  const bodyContent = (sermonBlock || testimoniesBlock || prayerBlock || membersBlock)
    ? sermonBlock + testimoniesBlock + prayerBlock + membersBlock
    : `<div class="section">
        <div class="section-label">Summary</div>
        <div class="section-body">${nl2br(content.raw)}</div>
       </div>`;

  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>The Morning Watch — ${datePretty}</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }

    body {
      font-family: Georgia, 'Times New Roman', serif;
      background: #f4f1ec;
      color: #1a1a2e;
      padding: 32px 16px;
    }

    .wrapper {
      max-width: 860px;
      margin: 0 auto;
      background: #ffffff;
      border-radius: 4px;
      overflow: hidden;
      box-shadow: 0 2px 12px rgba(0,0,0,0.08);
    }

    /* ── Masthead ── */
    .masthead {
      background: #1a2744;
      color: #ffffff;
      padding: 28px 36px 24px;
      border-bottom: 4px solid #c9a84c;
    }

    .masthead-eyebrow {
      font-family: Arial, sans-serif;
      font-size: 10px;
      letter-spacing: 3px;
      text-transform: uppercase;
      color: #c9a84c;
      margin-bottom: 6px;
    }

    .masthead-title {
      font-size: 30px;
      font-weight: bold;
      letter-spacing: 1px;
      margin-bottom: 4px;
    }

    .masthead-date {
      font-family: Arial, sans-serif;
      font-size: 13px;
      color: #a8b4c8;
      font-style: italic;
    }

    /* ── Hero strip ── */
    .hero {
      background: #c9a84c;
      color: #1a2744;
      padding: 10px 36px;
      font-family: Arial, sans-serif;
      font-size: 12px;
      font-weight: bold;
      letter-spacing: 2px;
      text-transform: uppercase;
    }

    /* ── Body ── */
    .body {
      padding: 32px 36px;
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 28px;
    }

    @media (max-width: 600px) {
      .body { grid-template-columns: 1fr; padding: 24px 20px; }
      .masthead { padding: 20px; }
    }

    /* ── Section card ── */
    .section {
      border-left: 3px solid #c9a84c;
      padding-left: 14px;
    }

    .section-label {
      font-family: Arial, sans-serif;
      font-size: 9px;
      letter-spacing: 2.5px;
      text-transform: uppercase;
      color: #c9a84c;
      margin-bottom: 8px;
      font-weight: bold;
    }

    .section-body {
      font-size: 14px;
      line-height: 1.75;
      color: #2c2c3e;
      white-space: pre-wrap;
    }

    /* ── Footer ── */
    .footer {
      background: #1a2744;
      color: #a8b4c8;
      text-align: center;
      padding: 16px 36px;
      font-family: Arial, sans-serif;
      font-size: 11px;
      letter-spacing: 1px;
    }

    .footer strong {
      color: #c9a84c;
    }
  </style>
</head>
<body>
  <div class="wrapper">

    <div class="masthead">
      <div class="masthead-eyebrow">Las Vegas Work Mission · Daily Devotional</div>
      <div class="masthead-title">The Morning Watch</div>
      <div class="masthead-date">${datePretty}</div>
    </div>

    <div class="hero">${dayLabel} · 7:00 AM Prayer Gathering</div>

    <div class="body">
      ${bodyContent}
    </div>

    <div class="footer">
      <strong>The Morning Watch</strong> · Auto-generated from gathering summary · Internal use only
    </div>

  </div>
</body>
</html>`;
}


// ============================================================
// UTILITIES
// ============================================================

function getOrCreateFolder(name) {
  const folders = DriveApp.getFoldersByName(name);
  if (folders.hasNext()) return folders.next();
  return DriveApp.createFolder(name);
}

function formatDate(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function formatDatePretty(date) {
  return date.toLocaleDateString("en-US", {
    weekday: "long", year: "numeric", month: "long", day: "numeric"
  });
}

function getGmailDateStr(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}/${m}/${d}`;
}

function addDays(date, n) {
  const d = new Date(date);
  d.setDate(d.getDate() + n);
  return d;
}

function nl2br(str) {
  return str.replace(/\n/g, "<br />");
}
