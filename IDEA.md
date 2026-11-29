# xpath Checker

- Ich möchte mit Github Action regelmäßig webseiten auf änderungen überprüfen.
- Dazu möchte ich ein kleines Tool schreiben, das mir die XPath-Elemente einer Webseite überprüft und mir mitteilt, ob sich diese geändert haben.
- Es soll vollständig auf Python basieren und in einer Github Action laufen.
- Ich möchte über änderungen per Pushover benachrichtigt werden.
- Ich möchte zusätzlich für jede Webseite eine Konfigurationsdatei haben, in der ich die XPath-Elemente und die URL der Webseite hinterlegen kann.
- Ich möchte zusätzlich für jede hinterlegte Webseite eine RSS Feed erstellen, der mir die Änderungen anzeigt.
- Das Hosting der RSS Feeds soll auf Github Pages erfolgen.
- Ich möchte, dass das Tool in der Lage ist, mehrere Webseiten gleichzeitig zu überwachen.
- Es soll eine Readme-Datei geben, die erklärt, wie man das Tool benutzt und konfiguriert.
- Die Readme-Datei soll auch erklären, wie man die Github Action einrichtet und wie man die Pushover-Benachrichtigungen konfiguriert.
- Die Readme-Datei soll auch erklären, wie man die RSS Feeds auf Github Pages hostet und wie man die Konfigurationsdateien für die Webseiten erstellt.
- Die REadme datei und die Dokumentation soll in Englisch verfasst sein..


Beispiel für eine Webseite die überwacht werden soll: https://magic.wizards.com/en/news/archive
Beispiel für das XPATH- Beispiel für das XPath-Element: `//article`

Die beiden Secrets für den Pushover Notification Service müssen in den Github Action Secrets hinterlegt werden:
- PUSHOVER_USER
- PUSHOVER_TOKEN