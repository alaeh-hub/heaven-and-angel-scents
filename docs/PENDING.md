# Pending

Things decided to wait. Remove an entry when it is built or dropped.

## How Balayan sells its mL (since 2026-12-27)

- **Works now:** Balayan requests mL of a scent, HQ sends it, Balayan receives it and sees it under "mL on hand".
- **Not built:** recording a sale of that mL. Balayan does not do refills. A sale or freebie there is bottles only.
- **Why:** the owner does not yet know how Balayan sells it.
- **Ask Balayan:** bottle it first or sell by the mL? Per mL or one price per amount? How is it measured?
- **Also waiting:** Manual Count cannot correct a branch's mL, there is no low-mL warning, and mL deliveries do not show in the Inventory Log.

## Online shop sales, such as Shopee (since 2026-12-27)

- There is no way to record them. They are listed in `docs/private/SHOPEE_SALES.md` (not committed).

## Equipment list (since 2026-12-28)

- **Wanted:** its own page for production tools (mixer, reusable gallon containers, funnels, measuring cups, scales) and used-up supplies (gloves, tissue, filters).
- **Each purchase:** name, type, quantity, price each, total, date bought, supplier, status (in use, broken, retired).
- **Changes no other number:** not materials, cost of goods, bottle cost, capital, purchases or profit. Its total shows on its own page and report only.
- **Buying again** is a new line. Broken items are marked, not deleted.
- **Optional, undecided:** a "Profit after equipment and supplies" line in the reports.
- **When built:** backup and restore, Clear data, Halo, reports and tests (see CLAUDE.md).

## Branch accounts are not in use yet (since 2026-12-28)

- **Problem:** Balayan does not use its account, so its stock in the system is not being kept up to date. It can make report figures wrong.
- **Affected:** stock totals, stock value, low stock and Balayan's sales (none recorded) in the reports, dashboard and daily email.
- **Not affected:** All Products (starts on Main Warehouse) and the Products report (HQ only).
- **Until it starts:** read Balayan figures as unconfirmed, and use the Main Warehouse figures.
- **For now (2026-12-29):** reports keep showing Balayan's stock. Nothing is left out or changed.
- **Missed sales:** a Manual Count fixes stock only. If Balayan already sold bottles, ask for that list and record them too.
- **To start:** give Balayan its login, have them do a Manual Count of their bottles, then record every sale.
- **Ask the owner:** were the bottles really sent there? Since when should Balayan's numbers count?
- **Optional, undecided:** a setting that leaves a branch out of reports until it starts.

## Cost reference for 50, 10 and 3 mL (since 2026-12-29)

- **Now:** 85 mL averages every perfume. Other sizes use only batches made for that size, so they may show nothing.
- **Idea:** same way for every size: average liquid cost per mL × size, plus that size's packaging, chemist and labor.
- **Waiting:** only 85 mL bottles are bought often, so the other sizes' packaging prices are not known.
- **Ask the owner:** are 50, 10 and 3 mL sold? Their bottle, sticker and seal prices? Is chemist and labor still ₱5 each?
- **Do not** use the 85 mL bottle price for smaller sizes: their reference would be wrong.
- **When built:** a place to pick packaging per size, and no reference until it is set. Saved base costs do not change.

## Stock of already mixed alcohol and water (since 2026-12-29)

- **Now:** there is no stock line for the mix. Only Perfume Alcohol and Distilled Water are counted, and a batch takes from each.
- **If some is already mixed:** count it as its two parts. Alcohol = mix × 5 ÷ 6, water = mix ÷ 6 (1000 : 200).
- **Check first** that it is not already inside those two numbers, then use Manual Count → Materials (water is in liters).
- **Ask the owner:** is there mixed stock now, and how many mL? Is mixing ahead a regular habit?
- **Optional, undecided:** its own stock line for the mix, with a step that moves alcohol and water into it.
- **When built:** batch production, costs, backup and restore, Manual Count, Halo, reports and tests (see CLAUDE.md).

## A1 on delivery DR-000003 (since 2026-12-29)

- **Wanted:** 5 bottles of A1 (Lacoste Red, 85 mL) on the delivery to Balayan.
- **Waiting:** the Main Warehouse shows 0 bottles of A1.
- **First:** set the real number with Manual Count → Bottles, or produce them. Then add the 5 to the delivery.
- **Note:** the app cannot change a received delivery; it has to be corrected in the database, on the computer where it was made.
