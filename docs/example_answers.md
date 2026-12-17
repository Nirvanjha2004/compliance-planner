# Answers to the 3 example scenarios (final setup)

Source: `reports\eval_final_all.json`; model `{'analyze': 'gemini-3.5-lite', 'extract': 'gemini-3.1-lite', 'draft': 'gemini-3.5-lite', 'verify': 'gemini-3.5-lite'}`; every quote is checked against the cited page.

## s01 (plan)

**Scenario:** A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?

### Plan

1. Ensure that retail clients running their own Python strategies via trading API are strictly classified as 'Tech-savvy Retail Investors' who develop their own algorithms using programming knowledge.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members who are registering such "Tech-Savvy Retail Client" shall take an undertaking from such clients that "such clients meet the requirements of the " -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Static IP is intended only for 'Tech-savvy Retail Investors' who develop their own algos using programming knowledge" -> **verified on page**
2. Mandatorily obtain a static IP address (primary, and optionally a secondary static IP for redundancy) from each tech-savvy retail client for API connectivity, and whitelist it.
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p2: "Stockbrokers may provide their clients with API access to their trading systems. To gain access, clients must mandatorily provide the stockbroker with a static " -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p2: "The client may give only one static IP address (primary), or provide additional Static IP address (secondary) for the purpose of connectivity redundancy" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p2: "The need for static IP is mandatory for API access for client generated algos and for algos generated via empanelled algo provider(s) using Vendor API Key or by" -> **verified on page**
3. Obtain an explicit written undertaking from each tech-savvy retail client confirming that they meet the SEBI definition of developing their own algorithms using programming knowledge and that they have no recourse to the Exchange investor grievance mechanism for losses incurred on account of the algo logic.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members who are registering such "Tech-Savvy Retail Client" shall take an undertaking from such clients that "such clients meet the requirements of the " -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "The undertaking shall further state that "As a "Tech Savvy Client" since we are developing our own algos using programming knowledge, we shall have no recourse " -> **verified on page**
4. Register each client algorithm exceeding the 10 orders-per-second (OPS) threshold with the Exchange through the broker using 5-level category disclosures and tag all resulting orders with the exchange-provided unique algorithm ID.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "all orders received via API from clients are considered Algo orders and require appropriate tagging including standardised tagging for cases where the OPS is wi" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p43: "members will need to register each algo with the Exchange with the only exception of "Tech Savvy retail investor (within OPS threshold)."" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Algos developed by tech-savvy retail investors themselves, using programming knowledge, shall also be registered with the Exchange, through their broker, only i" -> **verified on page**
5. Ensure all orders originating via client APIs are treated as algorithmic orders and properly tagged with standardised identifiers, including generic tagging (e.g., 99999 / 444444444444) for orders within the 10 OPS threshold.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "all orders received via API from clients are considered Algo orders and require appropriate tagging including standardised tagging for cases where the OPS is wi" -> **verified on page**
6. Enforce strict authentication protocols by prohibiting open APIs and providing access exclusively through unique client-specific API keys, broker-whitelisted static IPs, OAuth-based authentication, and two-factor authentication (2FA).
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p6: "Brokers shall be required to put in place system, processes and policies to ensure that open APIs are not permitted, and access is being provided only through a" -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "have OAuth (Open Authentication)3 based authentication only and all other authentication mechanisms shall be discontinued;  authenticate access to API through " -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "Trading members shall be required to put in place system, processes and policies to ensure that open API are not permitted, and access is being provided only th" -> **verified on page**
7. Route all algorithmic orders through an automated risk management system (RMS) performing price, quantity, and order value checks, while recognizing that the client bears responsibility for the strategy logic and RMS requirements when developing their own algo.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p48: "Trading member shall ensure that all algorithmic orders are routed through electronic / automated risk management system and meets the minimum levels of risk co" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "Algo is developed by tech-savy client - The entire responsibility of the logic of the strategy and RMS requirement as per SEBI/NSE circular will be ensured by t" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "Algo is developed by tech-savvy client - The entire responsibility of the logic of the strategy and RMS requirement as per SEBI/NSE circular will be ensured by " -> **verified on page**
8. Maintain comprehensive system logs of all trading activities, control parameters, orders, trades, and data points to facilitate an audit trail.
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p52: "The stock broker shall maintain logs of all trading activities to facilitate audit trail. The stock broker shall maintain record of control parameters, orders, " -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p39: "The system maintains logs of all trading activities including record of control parameters, orders, trades and data points emanating from trades executed throug" -> **verified on page**
9. Subject the algorithmic trading system to a system audit every six months and periodically submit compliance certificates to the exchange.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "A systems audit of the API /Algo Provider systems and software shall be periodically carried out by the broker as may be specified by the exchange and certifica" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "The stock brokers that provide the facility of algorithmic trading shall subject their algorithmic trading system to a system audit every six months in order to" -> **verified on page**

### Not allowed

1. Providing static IP access or API trading facilities to retail clients who are not classified as 'Tech-savvy Retail Investors'.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members and Algo Providers must not, under any circumstances, provide Static IP access to retail clients who do not fall under the category of 'Tech-sav" -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Static IP is intended only for 'Tech-savvy Retail Investors' who develop their own algos using programming knowledge" -> **verified on page**
2. Permitting open APIs or unauthenticated access for retail API trading.
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p6: "Brokers shall be required to put in place system, processes and policies to ensure that open APIs are not permitted, and access is being provided only through a" -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "have OAuth (Open Authentication)3 based authentication only and all other authentication mechanisms shall be discontinued;  authenticate access to API through " -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "Trading members shall be required to put in place system, processes and policies to ensure that open API are not permitted, and access is being provided only th" -> **verified on page**
3. Mapping a single static IP to multiple unrelated clients.
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p2: "A static IP can only be mapped to one client at a time. However, static IPs can be shared between clients provided such clients belong to one family as defined " -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p41: "static IPs can be shared between clients provided such clients belong to one family as defined in SEBI circular SEBI/HO/MIRSD/MIRSD-PoD1/P/CIR/2024/169 dated 3 " -> **verified on page**

### Open questions


## s02 (open_question)

**Scenario:** A research analyst wants to sell a strategy whose logic is hidden from subscribers and that places orders for them automatically, through several brokers. How can this be done compliantly?

### Plan

1. The research analyst wishing to deploy a black-box strategy (where logic is hidden from subscribers) must register as a Research Analyst and as an Algo Provider with the Stock Exchange.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "any RA wishing to deploy any Black Box Algo shall be required to become an Algo Provider before being able to provide a Black Box Algo." -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p5: "For Algos in category (ii), the algo provider shall:  Register as a Research Analyst and maintain a detailed research report for each such algo and confirm to " -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "For Blackbox Algos, the algo provider shall: 13.1.2.1. Register as a Research Analyst and maintain a detailed research report for each such algo and confirm to " -> **verified on page**
2. The Algo Provider must maintain a detailed research report for each black box algo and confirm to the exchanges that such report has been maintained.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p5: "For Algos in category (ii), the algo provider shall:  Register as a Research Analyst and maintain a detailed research report for each such algo and confirm to " -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "For Blackbox Algos, the algo provider shall: 13.1.2.1. Register as a Research Analyst and maintain a detailed research report for each such algo and confirm to " -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "8.7.2. For Blackbox Algos, the algo provider shall 8.7.2.1. Register as a Research Analyst and maintain a detailed research report for each such algo and confir" -> **verified on page**
3. Any change in the logic of a black box algo requires registering the strategy as a fresh algo with the exchange and maintaining a new detailed research report.
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "In case of any change in the logic governing the algo, register such algo as a fresh algo and maintain a detailed research report." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "8.7.2.2. In case of any change in the logic governing the algo, register such algo as a fresh algo and maintain a detailed research report." -> **verified on page**
4. The Algo Provider must be empanelled directly with each stock exchange where the algorithms are intended to trade.
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p4: "All algorithm (Algo) providers must be empanelled with exchanges in accordance with the guidelines set by each exchange. The algo provider(s) must be registered" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p1: "any Algo Provider, providing the facility to place algo orders with Brokers through API, shall require to be empanelled with Exchanges in a manner as stipulated" -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "The detailed criteria for empanelment of Algo Provider have been mentioned in NSE circular no. NSE/INVG/70309 dated September 19, 2025" -> **verified on page**
5. The algorithmic strategies must run on the trading member's (broker's) servers, and all order messages must originate from the broker's server.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "TM shall be responsible for the orders placed through any algo or otherwise. NSE circular NSE/INVG/67858 dated May 05, 2025 (Annexure to the circular Para (I) (" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "brokers shall be the principal while any algo provider or fintech/vendor (hereinafter referred to as "Algo Provider") shall act as its agent, while using the AP" -> **verified on page**
6. All algorithmic orders must be routed through the broker's electronic/automated risk management system to carry out pre-trade validations on risk parameters (quantity, price, order value).
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p48: "Trading member shall ensure that all algorithmic orders are routed through electronic / automated risk management system and meets the minimum levels of risk co" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p14: "The broker shall ensure that all orders received from API are routed through electronic/automated risk management systems of the broker to carry out appropriate" -> **verified on page**
7. Algorithmic orders placed via API must be tagged with the required unique identifier / tag (first 12 digits '444444444444' and 13th digit '0', '2', or '4', or NNF code).
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "the tagging shall be - first 12 digits would be "444444444444" and the 13 th digit would be "0", or "2", or "4" ." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "All algo orders originating/flowing through Application Programming Interface (API) extended by brokers to algo providers, shall be tagged with a unique identif" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p39: "All Algorithmic orders emanating from the system to be tagged with the 15-digit NNF code and unique algo identifier as specified by the Exchange from time to ti" -> **verified on page**
8. Brokers and empanelled algo providers may share subscription charges and brokerage, provided there is prominent and complete disclosure of all charges to the client with no conflict of interest.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p47: "Algo providers and brokers may share the subscription charges and brokerage collected from the client. However, prominent and complete disclosures of all the ch" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p4: "The broker may enter into a commercial arrangement with the algo provider, which may include sharing of fees. Additionally, the broker may establish a technical" -> **verified on page**
9. The broker must perform due diligence before onboarding any empanelled algo provider on its platform and notify all relevant exchanges of the arrangement.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p47: "Any broker who has a commercial, technical, or combined arrangement with an exchange empanelled algo provider must inform all relevant exchanges where the broke" -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "Before onboarding an empaneled algo provider on its platform, the broker shall also do the necessary due diligence." -> **verified on page**

### Not allowed

1. Hosting black box algos of multiple third-party research analysts under a single Algo Provider setup.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "the Algo Provider hosting black box algos of multiple third -party RAs is not possible." -> **verified on page**
2. Allowing algorithmic order messages to originate directly from the RA's or vendor's external servers instead of the broker's servers.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "TM shall be responsible for the orders placed through any algo or otherwise. NSE circular NSE/INVG/67858 dated May 05, 2025 (Annexure to the circular Para (I) (" -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p47: "The stock exchange shall ensure that all algorithmic orders are necessarily routed through broker servers located in India and through specified CTCL ID/ATS Use" -> **verified on page**
3. Using new algorithms or modifying existing approved algorithms through the API/Algo Provider facility without prior exchange approval/registration.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "Algorithmic trading i.e. generation of orders using automated execution logic is governed by Algorithmic trading guidelines issued by SEBI and Exchanges and req" -> **verified on page**
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that new algorithms and changes to existing approved algorithms are not used through the API/ALGO PROVIDER facility without prior approv" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p39: "Any modifications / Change to the registered decision support tool / Algorithm to be effected only on prior registration of Exchange." -> **verified on page**

### Open questions


## s03 (not_allowed)

**Scenario:** A fintech app with no SEBI registration wants to place orders for its users through a broker's API using one shared API key. Is this possible, and if not, what is the nearest compliant setup?

### Plan

1. The fintech app must be empanelled directly with the Stock Exchange (undergoing evaluation of background, infrastructure, and systems, meeting a minimum net worth of Rs. 1 Crore and 2 years of securities market experience) rather than operating without SEBI/Exchange empanelment, and the stock broker must perform due diligence on the Algo Provider before onboarding them.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p2: "For the purpose of provision of algo trading through APIs, brokers shall be the principal while any algo provider or fintech/vendor (hereinafter referred to as " -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "through API, shall require to be empaneled with Exchanges in a manner as stipulated by Exchanges. b) Exchanges shall specify the empanelment criteria for the al" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p64: "Algo provider desirous of being empaneled with the Exchange shall be evaluated on the basis of various parameters inter alia including background, infrastructur" -> **verified on page**
2. The fintech app must not use a single shared API key; instead, access must be provided strictly through a unique vendor client-specific API key and a static IP whitelisted by the broker, with open APIs strictly prohibited.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensure identification and " -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p11: "Trading members shall be required to put in place system, processes and policies to ensure that open API are not permitted, and access is being provided only th" -> **verified on page**
3. All algorithmic strategies and retail algorithms must be hosted on the broker's cloud servers or environment, with order messages originating from the broker's server.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "All Retail Algorithms, including those provided by empanelled Algo providers should be hosted on brokers' cloud servers/environment." -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server. This requirement is central to ensuring the " -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
4. API access must be authenticated exclusively using OAuth and SEBI-mandated two-factor authentication (2FA), with all other authentication mechanisms discontinued.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "have OAuth (Open Authentication)3 based authentication only and all other authentication mechanisms shall be discontinued;  authenticate access to API through " -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p11: "Trading members shall be required to have OAuth (Open Authentication) / SEBI mandated 2FA based authentication only or any authentication mechanism allowed / co" -> **verified on page**
5. The broker must ensure sound audit trails for all API orders and trades—including identification of the actual user and user-id—are maintained and available for at least 5 years.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p45: "The trading member should ensure sound audit trail for all API /Algo Provider orders and trades and be able to provide identification of actual user-id for all " -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p5: "The broker should ensure sound audit trail for all IBT / STWT / Client API /Vendor API orders and trades and be able to provide identification of actual user an" -> **verified on page**
6. If orders are below the 10 Orders Per Second (OPS) threshold, algorithmic registration with the exchange is not required, but the orders must still be tagged as 'Algo' with the generic Algo ID '99999'.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "all orders received via API from clients are considered Algo orders and require appropriate tagging including standardised tagging for cases where the OPS is wi" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p3: "If the flow of algo orders from the client to the broker via API is below the defined Threshold Order Per Second (TOPS) i.e. 10 OPS per exchange, the client wil" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p42: "The Threshold Order Per Second (TOPS) is initially set at not exceeding 10 orders per second and may be adjusted by the stock exchanges as needed after due noti" -> **verified on page**
7. If client orders exceed the 10 Orders Per Second (OPS) threshold, the broker must register each algorithm with the Exchange under the 'Client Direct API' category, providing 5-level category disclosures.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p43: "members will need to register each algo with the Exchange with the only exception of "Tech Savvy retail investor (within OPS threshold)"." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p43: "Trading Member seeking registration for providing algos to retail investors is allowed to provide the same under new category "Client Direct API"" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p3: "If a client wishes to place orders at a speed exceeding the Threshold Order Per Second (OPS) i.e. 10 OPS, they must register their algorithm with each Exchange " -> **verified on page**

### Not allowed

1. Using a single shared API key for multiple users from an unregistered fintech app
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensure identification and " -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "have OAuth (Open Authentication)3 based authentication only and all other authentication mechanisms shall be discontinued;  authenticate access to API through " -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p11: "Trading members shall be required to put in place system, processes and policies to ensure that open API are not permitted, and access is being provided only th" -> **verified on page**
2. Operating an Algo Provider facility or placing automated orders without Exchange empanelment and SEBI compliance
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p2: "For the purpose of provision of algo trading through APIs, brokers shall be the principal while any algo provider or fintech/vendor (hereinafter referred to as " -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "through API, shall require to be empaneled with Exchanges in a manner as stipulated by Exchanges. b) Exchanges shall specify the empanelment criteria for the al" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p64: "Algo provider desirous of being empaneled with the Exchange shall be evaluated on the basis of various parameters inter alia including background, infrastructur" -> **verified on page**

### Open questions


**Quote check:** 82 of 82 quotes found on the cited page.