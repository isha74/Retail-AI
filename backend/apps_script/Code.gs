/**
 * Optional Google Apps Script Web App for RetailAI_Data.
 * Deploy as: Extensions -> Apps Script -> Deploy -> New deployment -> Web app
 * Execute as: Me | Who has access: Anyone
 */

const SHEET_NAME = "Sheet1";
const HEADERS = [
  "Date",
  "Branch Name",
  "Branch ID",
  "Cash Collection (₹)",
  "Online Collection (₹)",
  "Number of Employees",
  "Customer Feedback"
];

function getOrCreateSheet() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.getSheets()[0];
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(HEADERS);
  }
  return sheet;
}

function doGet() {
  const sheet = getOrCreateSheet();
  const values = sheet.getDataRange().getValues();
  if (values.length <= 1) {
    return ContentService.createTextOutput(JSON.stringify({ rows: [] }))
      .setMimeType(ContentService.MimeType.JSON);
  }

  const headers = values[0];
  const rows = values.slice(1).map((row) => {
    const obj = {};
    headers.forEach((h, idx) => {
      obj[h] = row[idx];
    });
    return obj;
  });

  return ContentService.createTextOutput(JSON.stringify({ rows }))
    .setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  const sheet = getOrCreateSheet();
  const body = JSON.parse(e.postData.contents || "{}");

  const row = [
    body["Date"] || Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "dd/MM/yyyy HH:mm:ss"),
    body["Branch Name"] || "",
    body["Branch ID"] || "",
    Number(body["Cash Collection (₹)"] || 0),
    Number(body["Online Collection (₹)"] || 0),
    Number(body["Number of Employees"] || 0),
    body["Customer Feedback"] || ""
  ];

  sheet.appendRow(row);

  return ContentService.createTextOutput(JSON.stringify({ status: "ok", row }))
    .setMimeType(ContentService.MimeType.JSON);
}
