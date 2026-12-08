# The dashboard: who uses it, what for, and how it looks

Example: it's 19:30, dinner is ready, the kids are upstairs. You take your phone, open Patrick,
type "Dinner's ready", tap Show. Ten seconds, one hand. Every choice below serves moments like that.

## People

- **The owner.** Set Patrick up and pays for Claude. Wants quick control, and to see what
  Patrick did and what it cost.
- **Someone at home, or a guest.** Wants to write a message or pick a picture. Never set
  anything up, and should not need an explanation.

## Where and how

- On a phone, one hand, standing in the room. Often in the evening, so dark mode matters.
- Sometimes on a laptop, with a wide window and a mouse.
- Home Wi-Fi only, at http://patrick.local. The Pi is slow: a preview takes a few seconds
  the first time.
- No app to install: a web page, kept on the home screen.

## Scenarios

Each one: the situation, the steps, what the person must see, what can go wrong.

1. **Pair a phone (first visit).** Open the address → read one sentence on what happens →
   tap "Show code on Patrick" → the frame shows six digits → type them → in. Must see: that a
   code is showing and for how long. Can go wrong: wrong code, code timed out, too many wrong
   codes (locked for an hour). Each says what to do next.
2. **Write a message.** Open → type → tap Show → the preview shows the new words. Must see:
   the limit (200 characters) and that long text rolls. Can go wrong: empty text, Patrick does
   not answer.
3. **See what is on screen.** Open → the first thing on the page is the frame's picture,
   moving, with its name and whether it is a favorite.
4. **Keep what is on screen.** Tap Save → it says "Saved as dragon" → Save goes away, because
   it is now a favorite.
5. **Show a favorite.** Favorites → recognise it by its picture → tap Show → that card now
   says "On screen".
6. **Shuffle.** Tap Shuffle → the page says a random favorite shows every 30 minutes.
7. **Delete a favorite.** Tap the bin → a dialog asks "Delete Dragon?" and says what that
   means → Delete or Cancel. Never deleted by one stray tap.
8. **See what Patrick did.** History → newest first, by day: who asked (voice or a phone),
   what was asked, what Patrick did.
9. **Check the cost.** History → this month's Claude cost and number of spoken requests at
   the top; each Claude request shows its own cost.
10. **A request failed.** History → the entry is marked as failed, in words, with the reason.
11. **Forget a phone.** Phones → see every paired phone and which one is this one → Forget →
    a dialog confirms. Forgetting this phone leads back to pairing.
12. **Use it on a laptop.** Same pages; the page names move into the top bar and the content
    uses the width instead of stretching.
13. **Nothing there yet.** No favorites, no history: the page says so and says how to get some.
14. **Patrick does not answer.** The page still opens, and says the screen can't be reached.
15. **Patrick has no Wi-Fi (new home, new router).** The frame shows a QR code and "NO WIFI,
    SCAN TO SET UP" → scan it → the phone joins Patrick's own hotspot and the page opens by
    itself → pick the network, type its password, tap Connect → the frame joins it and the QR
    code goes away → back on the home Wi-Fi, patrick.local is the dashboard again. Can go
    wrong: wrong password (the QR code comes back, scan again), no network in range. The
    hotspot has a password that only the QR code carries, so only someone who sees the frame
    can join it and pick a network.

## User stories, with the check that proves each one

- As anyone at home, I want to write words on the frame in seconds, so a message is seen now.
  *Check: the message field and Show are on the first page, right under the frame's picture.*
- As anyone at home, I want to see what the frame shows now, so I know what my change replaces.
  *Check: the live preview and its name are on the first page, visible without scrolling on a phone.*
- As anyone at home, I want proof that my tap worked, so I don't tap twice.
  *Check: after every action the page says what happened, and the page itself shows the new state.*
- As anyone at home, I want to find a favorite by its picture, so I don't need to know its name.
  *Check: every favorite shows a moving preview; the one on screen is marked.*
- As anyone at home, I want deleting to ask first, so a stray tap loses nothing.
  *Check: Delete opens a dialog that names the favorite; only its Delete button deletes.*
- As the owner, I want to see what Claude cost this month, so the bill never surprises me.
  *Check: History starts with this month's cost and request count.*
- As the owner, I want to see why a spoken request failed, so I can fix it or rephrase.
  *Check: failed entries carry an error icon, the word "Failed" and the reason.*
- As the owner, I want only people in the room to pair, so a neighbour on the Wi-Fi can't.
  *Check: pairing needs the code the frame shows; nothing but the pairing page opens without it.*
- As the owner, I want to remove a phone, so a guest's access ends.
  *Check: Phones lists every paired phone, marks this one, and Forget asks first.*
- As the owner, I want to give Patrick a new Wi-Fi with only my phone, so I never need a
  keyboard, a cable or the Mac.
  *Check: with no Wi-Fi the frame shows a code to scan, and the page it leads to lists the
  networks around and takes a password.*
- As a guest, I want pairing to explain itself, so I need no help.
  *Check: one sentence, one button, then one field. Errors say what to do next.*
- As someone with poor eyesight or big thumbs, I want readable text and big targets.
  *Check: every control has a place to tap of at least 48 by 48, text contrast is at least
  4.5 to 1, and the page works with a keyboard and a screen reader.*
- As someone in a dark room, I want the page dark when my phone is.
  *Check: the page follows the phone's light or dark setting.*

## Tabs

Five tabs of one page, one job each:

- **Screen** (the first tab): what is on the frame now, with Save and Shuffle; write a message.
- **Draw**: the screen as a canvas. A finger draws in ten colors, a photo fills it, and Patrick
  shows each stroke as it is made. The drawing stays until a scene is shown, or "Back to scene".
- **Favorites**: the saved scenes as a grid of previews, with Show and delete.
- **History**: this month's cost, then what Patrick did, by day.
- **Phones**: the paired phones.

Before pairing there is only the pairing page. While Patrick has no Wi-Fi there is only the
page to set the Wi-Fi up, in the same look, whatever address the phone asks for.

## The look

Example: the Screen page opens with Patrick itself, drawn in its terracotta case with the live
picture behind a grid of 64 by 32 lights. Right under it is the field to write on it.

The look comes from two designs the owner made for the frame, and the motion from one site:

- **By night: the "Pixel Frame — Remote" design.** A near-black page (#111215), panels one step
  lighter, an orange accent (#ff6b35), the frame drawn as hardware, small mono labels, chips,
  and a bar of pills to switch between pages.
- **By day: the "Pixel Frame" landing page.** Warm paper (#f4f3ef), white cards with a thin
  line around them, ink pill buttons, big tight headings, a blurred bar on top, rows in one
  rounded box, boxes with a mono label over a strong figure.
- **Motion: lagma.eu.** Things fade, rise 8 pixels and grow from 97% into place; controls
  answer in 150 ms on one easing curve and sink a pixel when pressed; headers stay while the
  page scrolls under them.

The rules:

- **Color.** The page follows the phone's light or dark setting. One accent, orange: the favorite
  on screen, the field in focus, the focus ring. Red only for failures and for the button that
  deletes or forgets. Small orange text uses the darker #b84217 by day so it stays readable.
- **Type.** The phone's own sans for text. Mono, small, uppercase and spaced for labels
  ("ON SCREEN NOW"), plain mono for times, costs and the frame's address. Headings bold and tight.
- **The frame, drawn.** The case in its real color (terracotta, #c4623f), the dark screen in it,
  the moving preview, and over it the gaps between the lights. Before pairing the same drawing
  shows where to look for the code; the code itself is only ever on the real screen.
- **Shape.** Cards 20, rows of a list in one box of 16, fields 12, chips 10, buttons full pills.
- **Buttons.** One ink pill per page for the main action. Chips for the rest (Save, Shuffle,
  Show, Forget). Labels of one to three words, never wrapped.
- **Navigation.** The four page names in one bar, with a pill behind the current one: floating
  at the bottom on a phone, inside the top bar from 840 wide. The top bar names the frame, its
  address, and shows a green dot while its screen answers.
- **Lists.** Icon, label, supporting text, then time and cost in mono; same positions on every row.
- **Feedback.** After an action a dark bar says what happened. Good news leaves after 6 seconds,
  because the page shows the change too; a failure stays until dismissed.
- **Dialogs.** Only for decisions that block: deleting, forgetting. The headline names the
  thing ("Delete Dragon?"), never "Are you sure?". Cancel, then the confirming button at the edge.
- **Motion.** Going to another page: the bars stay, the pill slides to the new page's name, the
  page fades through, and its parts come in one after the other. A form that comes back to its
  own page does not replay that. A light passes over a dark screen until its picture arrives.
  History rows come in as they scroll into view, and each day's name stays under the top bar
  while its rows pass. All of it is off when the phone asks for less motion.
- **Accessibility.** A place to tap of at least 48 by 48 for every control; text contrast of at
  least 4.5 to 1; landmarks (banner, navigation, main) and headings in order; a visible focus
  ring; fields at 16 pixels so an iPhone does not zoom in on them.

Kept from Material Design 3, which an earlier version followed: its layout breakpoint at 840,
its tap sizes, its rules for dialogs, and its icons (Material Symbols).

Where we differ from the two designs and from lagma.eu: a paired phone gets one page that holds
every tab, the way most apps on a phone work. The `#` in the address picks the tab that shows,
with styles alone, so a tap on a tab asks Patrick nothing and shows at once. One small script of
our own (`static/dashboard.js`) sends the forms, opens the dialogs and reads the page again every
few seconds, so nothing waits for a page to load and what the voice changed shows up by itself.
It also runs the Draw tab: the canvas is the screen's 64 by 32 lights, sent whole to Patrick at
every stroke. The browser is told to run that script and no other, and to talk to Patrick only.
Without the script the tabs and the forms still work as plain pages; only Draw needs it. The
pages before pairing (Wi-Fi setup, the pairing code) run no script at all.

The motion is all CSS: the pill slides to the tab's name, a tab fades in, and scrolling effects
use the browser's scroll timelines. A browser without them shows the same pages without that
motion.
