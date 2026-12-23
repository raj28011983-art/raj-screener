# RAJ Screener ko clients ke liye hamesha online rakhna (computer band ho tab bhi)

"Share on Mobile" wala link tumhare computer se chalta hai: computer band = link band, aur har baar naya link.
Clients ke liye ek **pakka link** chahiye (jaise `https://raj-screener.streamlit.app`) jo kisi bhi phone ke
Chrome mein khule, koi app install nahi. Sabse aasaan free tareeka: **Streamlit Community Cloud**.

## Kya chahiye
- Ek free **GitHub** account (github.com)
- Ek free **Streamlit Community Cloud** account (share.streamlit.io, GitHub se login)
- **RAJ-Screener-Cloud.zip** (isme upload karne wali saari files tayyar hain)

## Steps (ek baar, ~15 minute)
1. **GitHub**: github.com > New repository > naam `raj-screener` > **Private** chuno > Create.
2. RAJ-Screener-Cloud.zip ko unzip karo. Repository page par **Add file > Upload files** dabao aur folder
   ki saari files (aur `.streamlit` folder) drag karke daalo > **Commit changes**.
   (`.streamlit` folder zaroor daalo: aankhon ke liye halke rang usi mein hain. Na ho to app chalegi, bas rang alag dikhenge.)
3. **share.streamlit.io** kholo > GitHub se login > **Create app** > "Deploy a public app from GitHub".
   Repository: `raj-screener`, Branch: `main`, Main file: `dashboard.py`.
   App URL mein naam rakho, jaise `raj-screener`.
4. **Advanced settings > Secrets** mein clients ke password daalo (har client ka alag):
   ```
   passwords = ["client1-pass", "client2-pass", "client3-pass"]
   ```
   Save > **Deploy**. 2-5 minute mein link ready: `https://raj-screener.streamlit.app`
5. Ye link aur client ka password WhatsApp par bhej do. Client Chrome mein kholega, password daalega, bas.

## Client ko hatana / naya password
share.streamlit.io > apni app > **⋮ > Settings > Secrets** > list se password hatao ya naya daalo > Save.
App apne aap restart hoti hai.

## Online link par OI (Open Interest) kaise chalega
NSE online server ko aksar block karta hai, isliye wahan OI ke liye **Dhan** jodna padta hai (Dhan ka paid Data API
chahiye). share.streamlit.io > apni app > **⋮ > Settings > Secrets** mein passwords ke neeche ye 2 lines daalo:
```
dhan_client_id = "1100012345"
dhan_access_token = "yahan-poora-token"
```
Save karo. Token 24 ghante chalta hai, isliye roz naya token yahin badalna padega.
- Token sirf Secrets mein daalo, **GitHub ki files mein kabhi nahi**, aur kisi ko mat bhejo.
- Dhan se sirf option chain (PCR, support / resistance, max pain) aata hai. **Buildup** NSE se aata hai, isliye
  online link par shayad na chale. Apne PC par try karo.
- Ye lines daalne par prices bhi Dhan se aayenge aur clients ke scan aapke Dhan account se chalenge. Dhan ki sharten
  (data doosron ko dikhana) pehle Dhan se confirm kar lo.
- Dhan nahi lena ho to: OI apne PC par dekho, ya "Share on Mobile" wala link do (wo aapke PC se chalta hai).

Extra suraksha (optional): app ki **Settings > Sharing** mein "Only specific people can view" chun ke
clients ke email bhi daal sakte ho. Tab client ko email se login karna padega.

## Update kaise kare
Jab naya RAJ Screener version aaye, GitHub repository mein wahi files dobara upload karo (Upload files >
same naam wali files replace ho jaati hain). App 1-2 minute mein update ho jaati hai.

## Dhyan rakhne wali baatein (limits)
- **Yahoo data**: cloud server sab users ke liye ek hi IP se Yahoo se data leta hai. Zyada scan (Nifty Cash
  ~2,000 stocks) par Yahoo kabhi-kabhi rok deta hai (rate limit). Clients ko **Nifty 50 / Nifty 500**
  aur **Search any stock** use karne ko bolo. Prices 15-30 min cache hote hain, isse load kam rehta hai.
- **Data delayed** hota hai (intraday ~15 min). Order flow sirf candles se ANDAZA hai.
- Free app kuch ghante koi use na kare to **so jaati hai**. Pehla client link kholega to
  "Yes, get this app back up" dabana padega, 1 minute mein chalu.
- Free plan mein memory kam hai (~1 GB). Ek saath bahut saare clients bade scan karein to slow ho sakta hai.
  Zyada clients ho jaayein to paid server (jaise koi chhota VPS, ~₹500-1,000/mahina) par same files chala sakte hain.
- Scan ke Excel files cloud par temporary hote hain (restart par mit jaate hain). Download button se le lo.

## Zaroori: SEBI rules
Clients ko (khaas kar paise lekar) **buy/sell levels ya tips** dena India mein SEBI ke **Research Analyst /
Investment Adviser** rules mein aa sakta hai. Bina registration ke paid tips dena mana hai.
App mein "educational screening aid, not investment advice" likha hai, lekin ye registration ki jagah nahi leta.
Clients ko paise lekar doge to pehle kisi CA / SEBI compliance expert se puchh lo.
