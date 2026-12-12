/* Server presets (checked 12/2026). */
const PRESETS = {
  websupport:{name:'Websupport', color:'#0ea5e9', hint:'hintWS',
    imap:['imap.m1.websupport.sk','ssl',993], pop3:['pop3.m1.websupport.sk','ssl',995], smtp:['smtp.m1.websupport.sk','ssl',465]},
  webhouse:{name:'WebHouse', color:'#f97316',
    imap:['mail.webhouse.sk','ssl',993], pop3:['mail.webhouse.sk','ssl',995], smtp:['mail.webhouse.sk','starttls',587]},
  gmail:{name:'Gmail', color:'#e11d48', hint:'hintGM',
    imap:['imap.gmail.com','ssl',993], pop3:['pop.gmail.com','ssl',995], smtp:['smtp.gmail.com','ssl',465]},
  custom:{name:'', color:'#8b5cf6', imap:['','ssl',993], pop3:['','ssl',995], smtp:['','ssl',465]}
};
const PORTS = {imap:{ssl:993,starttls:143,none:143}, pop3:{ssl:995,starttls:110,none:110}, smtp:{ssl:465,starttls:587,none:25}};

