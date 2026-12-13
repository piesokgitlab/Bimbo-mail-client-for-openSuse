/* Server presets (checked 12/2026). */
const PRESETS = {
  websupport:{name:'Websupport', color:'#0ea5e9', hint:'hintWS',
    imap:['imap.m1.websupport.sk','ssl',993], pop3:['pop3.m1.websupport.sk','ssl',995], smtp:['smtp.m1.websupport.sk','ssl',465]},
  webhouse:{name:'WebHouse', color:'#f97316',
    imap:['mail.webhouse.sk','ssl',993], pop3:['mail.webhouse.sk','ssl',995], smtp:['mail.webhouse.sk','starttls',587]},
  gmail:{name:'Gmail', color:'#e11d48', hint:'hintGM',
    imap:['imap.gmail.com','ssl',993], pop3:['pop.gmail.com','ssl',995], smtp:['smtp.gmail.com','ssl',465]},
  icloud:{name:'iCloud', color:'#3b82f6', hint:'hintIC',
    imap:['imap.mail.me.com','ssl',993], smtp:['smtp.mail.me.com','starttls',587]},
  microsoft:{name:'Microsoft', color:'#0078d4', hint:'hintMS',
    imap:['outlook.office365.com','ssl',993], pop3:['outlook.office365.com','ssl',995], smtp:['smtp-mail.outlook.com','starttls',587]},
  custom:{name:'', color:'#8b5cf6', imap:['','ssl',993], pop3:['','ssl',995], smtp:['','ssl',465]}
};
// one colour per mailbox (the same list is in config.py)
const PALETTE = ['#0ea5e9','#8b5cf6','#10b981','#f59e0b','#ef4444','#ec4899','#3b82f6','#14b8a6','#84cc16','#f97316'];
const PORTS = {imap:{ssl:993,starttls:143,none:143}, pop3:{ssl:995,starttls:110,none:110}, smtp:{ssl:465,starttls:587,none:25}};

