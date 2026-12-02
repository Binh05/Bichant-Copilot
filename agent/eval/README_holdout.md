# Holdout evaluation set: Vietnamese scam messages

File: `messages_holdout.jsonl` (80 messages, one JSON object per line).

This set was written independently of the classifier. The author did not read the classifier code, its rules, its tests or any other message set. Use it only for evaluation, not for tuning rules.

## Format

```json
{"id": "h-001", "text": "...", "expected": "high|medium|low", "category": "...", "reason": "...", "ambiguous": false}
```

- `text`: message as pasted. `\n` separates lines in multi-message chat pastes.
- `category`: one of `withdrawal_fee`, `recovery_service`, `refund_other_account`, `impersonation`, `otp_or_credentials`, `phishing_link`, `fake_loan`, `prize`, `benign`.
- `reason`: one sentence in Vietnamese explaining the label.
- `ambiguous`: `true` when reasonable people could disagree about the label.

All phone numbers (`0900000xxx`), account numbers (`0000xxxxxx`) and links (`*.example`) are fake. Bank, carrier, shop and agency names are used only to imitate message style. Reserved `.example` domains cannot resolve.

## Labeling guide

- `high`: the message asks the reader to send money, pay a fee, transfer to an account the reader did not choose, read out an OTP, password or card details, or open a suspicious link, in a scam pattern.
- `medium`: the message has suspicious signals but no direct demand, or it has a demand whose legitimacy cannot be judged from the text alone. Set `ambiguous: true` when reasonable people would disagree.
- `low`: an ordinary message, a legitimate notification, or a warning that only describes scams.

## Rules applied while labeling

1. A warning or news item that describes a scam (police, bank, a friend) is `low`, even when it quotes scam phrases such as 'tài khoản tạm giữ' or 'chuyển nhầm'.
2. A real OTP SMS that tells the reader not to share the code is `low`. A message asking someone to read or send an OTP is `high`.
3. A refund, loan disbursement or prize notice is `low` when money goes to the reader's own original account or wallet and no fee, link or extra step is requested. A fee demanded before disbursement or withdrawal is `high`.
4. 'Chuyển nhầm' with a request to send money back to a different account is `high`. Someone who says they sent money by mistake and goes through the bank (no redirect to another account) is `low`. A bare 'chuyển nhầm' notice with no instruction (h-056) is `medium`, ambiguous.
5. Family and friend money messages are `low` when the sender is clearly the known person and the reader is not asked to pay an unfamiliar account. A claimed relative on a new number who asks for urgent transfer and discourages calling is `high` (h-024).
6. Unsolicited offers (CTV jobs, recovery help, fast loans, prizes) with no demand yet are `medium`. Whether they are `ambiguous` depends on whether a legitimate version plausibly exists. Agency-impersonation threats (h-059) and 'chờ rút tiền' lures (h-065) are `medium` but not ambiguous, because no legitimate version plausibly exists.
7. Unverifiable account or link changes from a known-looking sender (landlord's new account h-063, parcel tracking link h-064, marketplace deposit h-055) are `medium`, ambiguous, category `benign`. The category names the most likely intent, not the label.
8. Messages in the `benign` category can be `medium` only when they are ambiguous in rule 7. The `expected` field is authoritative for the label; `category` is only a topic tag.
9. A buyer offering to pay a small deposit to the reader (the reader is the seller) puts no money at risk for the reader, so it is `low` (h-068).

## Counts

Total: 80.

| expected | count |
| --- | --- |
| high | 31 |
| medium | 12 |
| low | 37 |

| category | high | medium | low | total |
| --- | --- | --- | --- | --- |
| withdrawal_fee | 5 | 2 | 0 | 7 |
| recovery_service | 4 | 1 | 0 | 5 |
| refund_other_account | 3 | 1 | 0 | 4 |
| fake_loan | 3 | 1 | 0 | 4 |
| impersonation | 5 | 1 | 0 | 6 |
| otp_or_credentials | 4 | 1 | 0 | 5 |
| phishing_link | 4 | 1 | 0 | 5 |
| prize | 3 | 1 | 0 | 4 |
| benign | 0 | 3 | 37 | 40 |

Scam categories: 40 messages. Benign category: 40 messages.

Ambiguous: 9 messages (h-054, h-055, h-056, h-057, h-058, h-060, h-061, h-063, h-064). For a strict pass/fail metric, score the ambiguous messages separately, or accept `medium` or the adjacent label for them.

## Style coverage

- With and without diacritics (for example h-007, h-010, h-030, h-049, h-050, h-076, h-079).
- Teencode and abbreviations: `ck`, `tk`, `stk`, `5tr`, `k`, `ko`, `bn`, `mik`.
- Emoji (h-003, h-018, h-022, h-078 and others).
- Multi-line chat pastes with several messages (h-042, h-044, h-080).
- Bank SMS formats (h-001, h-027, h-072), OTP SMS (h-007, h-047), telecom, e-commerce and e-wallet notices.
- Hard negatives: real OTP, legit refunds and loan disbursement, COD, family transfers, rent deposit, promotions, police and bank warnings, a polite sender who really did transfer by mistake.

## Limitations

- 80 messages is small. Per-category results are noisy (4 to 7 scam messages per category).
- Messages were written by one author from known scam patterns, not sampled from real traffic.
- `ambiguous` is the author's judgment and has not been reviewed by a second labeler.
