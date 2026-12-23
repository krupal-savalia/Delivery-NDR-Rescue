# Discovery note: Dellivery NDR rescue

## Users
- **Customer** with a failed cash-on-delivery order. Replies in English, Hinglish, Hindi or Tamil, and is sometimes angry.
- **NDR desk** (40 people, Gurugram). Watches conversations and takes over when needed.
- **Ops head.** Wants to see how many shipments were rescued and what each rescue costs.
- **Brands** (Dellivery ships for 2,000). Pay for returns and object to any unauthorised promise.

## Today’s process
About 18% of COD shipments fail on the first attempt. The desk calls customers from a spreadsheet and reaches about 35%, usually after the courier has marked the shipment for return. Each return costs the brand ₹150 to ₹200.

## Success metrics (4-week pilot)
| Metric | Today | Target | How measured |
| --- | --- | --- | --- |
| RTO rate, pilot brands | 31% | below 24% | RTOs ÷ NDR shipments, from the TMS |
| Re-attempt success | not given | above 70% | Delivered re-attempts ÷ booked re-attempts |
| Median time to resolve | not given | under 2 hours | First message to TMS write |
| Time to first contact | after return is marked | within 30 minutes | Failed attempt to first message |
| Cost per rescued shipment | not given | ₹10 or less | Messaging and LLM cost ÷ rescued |

The sandbox has no delivery result, so re-attempt success needs that data from Dellivery (assumption: the TMS can provide it). The pilot console shows the average time to resolve, not yet the median.

## Scope
- Read NDR events by polling, with the webhook as a shortcut.
- Chat on a web page in four languages.
- Collect one outcome: new slot, corrected address with landmark and pincode check, switch to prepaid, or return. Confirm before writing.
- One reminder, then hand over to the desk. STOP opts out.
- Ops Console with filters, transcript, timeline, takeover and metrics.

## Non-scope
- Real WhatsApp delivery (needs business verification and approved templates).
- Voice calls, refunds, discounts, free delivery, payment collection.
- Courier routing and changes to the TMS.

## Risks
| Risk | Mitigation |
| --- | --- |
| TMS errors or lost responses cause a double booking | Retries with one saved key; check current state before writing |
| The bot misreads a reply and books wrongly | Customer confirms first; desk can take over |
| Customer data reaches third-party AI | No LLM today; mask phone and address before adding one |
| “Never ordered” is mistaken (family member ordered) | Confirm once, then mark return; keep it on the timeline |
| Rules miss unfamiliar wording | Track unanswered messages; add an LLM fallback |
| Free hosting restarts or sleeps | Database outside the app; keep-awake ping |
| Messaging without consent | One reminder only; permanent opt-out. Consent basis to confirm with legal (assumption) |

## Assumptions to confirm
- The pilot covers a few brands, not all 2,000.
- A customer who opted in to delivery updates may be messaged on chat.
- Slots mean morning, afternoon and evening, today to three days ahead, never Sunday.
