# Answers to the 3 example scenarios (final setup)

Source: `reports/eval_ds_all28_final_all.json`; model `{'analyze': 'deepseek-v4-flash', 'extract': 'deepseek-v4-flash', 'draft': 'deepseek-v4-flash', 'verify': 'deepseek-v4-flash'}`; every quote is checked against the cited page.

## s01 (plan)

**Scenario:** A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?

### Plan

1. Classify each retail client requesting API access as either a 'Tech-savvy Retail Investor' (develops own algos using programming knowledge) or a non-tech-savvy client, and ensure only tech-savvy clients are provided static IP access for running their own Python strategies.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members and Algo Providers must not, under any circumstances, provide Static IP access to retail clients who do not fall under the category of 'Tech-sav" -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Static IP is intended only for 'Tech-savvy Retail Investors' who develop their own algos using programming knowledge (As per SEBI circular SEBI/HO/MIRSD/MIR" -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members who are registering such "Tech-Savvy Retail Client" shall take an undertaking from such clients that "such clients meet the requirements of the " -> **verified on page**
2. Obtain a signed undertaking from each tech-savvy retail client confirming they meet the SEBI definition of 'Tech-savvy' (develop own algos using programming knowledge) and that they waive recourse to the Exchange investor grievance mechanism for losses due to algo logic.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members who are registering such "Tech-Savvy Retail Client" shall take an undertaking from such clients that "such clients meet the requirements of the " -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "we shall have no recourse to the Investor Grievance mechanism of the Exchange in the event of losses incurred on account of the logic of Algo used." -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Undertaking not obtained by Trading Member for 'Tech- savvy Retail Client' in case of Retail Algo Rs. 5,000/- per client, subject to maximum penalty of Rs. 1 la" -> **verified on page**
3. Register each algo strategy with the Exchange through the broker, unless the client is a tech-savvy retail investor whose algo order flow is within the 10 OPS threshold (in which case registration is not required).
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p43: "Trading Member seeking registration for providing algos to retail investors is allowed to provide the same under new category "Client Direct API" and members wi" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p3: "The Threshold Order Per Second (TOPS) is initially set at not exceeding 10 orders per second and may be adjusted by the stock exchanges as needed after due noti" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p9: "Algo registration is applicable only through CTCL and DMA." -> **verified on page**
4. Tag all algo orders from retail clients with the appropriate standardised tagging: first 12 digits '444444444444' and 13th digit '0', '2', or '4' for orders within the 10 OPS threshold; for registered algos, use the unique algo ID provided by the Exchange.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Client static IP is required only in case of Tech savvy Investor using API." -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p2: "All algo orders originating/flowing through Application Programming Interface (API) extended by brokers to algo providers, shall be tagged with a unique identif" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p4: "To register the algorithm, the client must provide the necessary details to the broker, who will forward this information to the relevant exchange(s). The excha" -> **verified on page**
5. Implement pre-trade risk management checks at both order level and client level, including price band checks, quantity limits, and order value checks, and route all algo orders through an electronic/automated risk management system.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p48: "Trading member shall ensure that all algorithmic orders are routed through electronic / automated risk management system and meets the minimum levels of risk co" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p3: "Clients can use API connectivity only for implementing automated trading systems, computer algorithms, or other software-based trading solutions to automate the" -> **verified on page**
6. Prohibit the use of Market orders for all algo orders, and prohibit IOC and Market orders in the Commodity Derivatives segment.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Algo orders with order type as Market Order are not permitted." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Immediate Or Cancel (IOC) and Market orders shall not be allowed to be placed using algorithmic trading." -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Algo orders with order type as Market Order are not permitted " and as per point 8.1.2.1 of NSE circular NSE/MSD/67753 dated April 29, 2025 , "Immediate Or Canc" -> **verified on page**
7. Ensure that the broker does not permit open APIs; provide access only through a unique client-specific API key and whitelisted static IP, with OAuth-based authentication and two-factor authentication.
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensure identification and " -> **verified on page**
8. Maintain logs of all trading activities, control parameters, orders, trades, and data points from algo trading for audit trail purposes, and have real-time monitoring systems to identify malfunctioning algos, informing the Exchange immediately of any incidents.
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p52: "The stock broker has real-time monitoring systems to identify algorithms that may not behave as expected. Stock broker shall keep stock exchange informed of suc" -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p52: "The stock broker shall maintain logs of all trading activities to facilitate audit trail. The stock broker shall maintain record of control parameters, orders, " -> **verified on page**
9. Inform the Exchange of any modification or change to approved algos or systems used for algos; in the Commodity Derivatives segment, obtain prior approval from the Exchange for any such changes.
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p52: "The stock broker shall inform the stock exchange on any modification or change to the approved algos or systems used for algos. Further, in case of commodity de" -> **verified on page**
10. Ensure that the broker is fully responsible and liable for all orders emanating through the API facility, and that only clients fulfilling eligibility criteria are permitted to use the facility.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "The broker shall be fully responsible and liable for all orders emanating through their API /Algo Provider systems. It shall be the responsibility of the broker" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p6: "It shall be the responsibility of the broker to ensure that only clients who fulfil the eligibility criteria are permitted to use the IBT / STWT / Client API / " -> **verified on page**
11. Conduct periodic systems audits of the API/Algo Provider systems and software as specified by the Exchange, and submit certificates to the Exchange.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "A systems audit of the API /Algo Provider systems and software shall be periodically carried out by the broker as may be specified by the exchange and certifica" -> **verified on page**

### Not allowed

1. Providing static IP access to retail clients who are not tech-savvy retail investors (i.e., those who do not develop their own algos using programming knowledge).
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members and Algo Providers must not, under any circumstances, provide Static IP access to retail clients who do not fall under the category of 'Tech-sav" -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Static IP is intended only for 'Tech-savvy Retail Investors' who develop their own algos using programming knowledge (As per SEBI circular SEBI/HO/MIRSD/MIR" -> **verified on page**
2. Allowing retail clients to use unregistered algos (except tech-savvy retail investors within the 10 OPS threshold) without registering each algo with the Exchange.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p43: "Trading Member seeking registration for providing algos to retail investors is allowed to provide the same under new category "Client Direct API" and members wi" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p9: "Algo registration is applicable only through CTCL and DMA." -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p3: "All such algo orders via API which are below the defined Threshold Order Per Second (TOPS), require registration with the Exchange and a generic algo ID shall b" -> **verified on page**
3. Permitting algo orders with Market order type, and IOC/Market orders in the Commodity Derivatives segment.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Algo orders with order type as Market Order are not permitted." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Immediate Or Cancel (IOC) and Market orders shall not be allowed to be placed using algorithmic trading." -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Algo orders with order type as Market Order are not permitted " and as per point 8.1.2.1 of NSE circular NSE/MSD/67753 dated April 29, 2025 , "Immediate Or Canc" -> **verified on page**
4. Providing open APIs or allowing access without a unique client-specific API key and whitelisted static IP, or using authentication mechanisms other than OAuth and two-factor authentication.
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensure identification and " -> **verified on page**
5. Allowing clients to use new algorithms or changes to existing approved algorithms without prior approval from the Exchange.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that new algorithms and changes to existing approved algorithms are not used through the API/ALGO PROVIDER facility without prior approv" -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p52: "The stock broker shall inform the stock exchange on any modification or change to the approved algos or systems used for algos. Further, in case of commodity de" -> **verified on page**

### Open questions

1. Could not be substantiated from the documents: Ensure that tech-savvy retail clients host and run their Python algos at their own end using a whitelisted static IP, and that order messages originate from the broker's server (i.e., the algo logic resides at the client's end but orders are routed through the broker's systems). (because: NSE circul

## s02 (open_question)

**Scenario:** A research analyst wants to sell a strategy whose logic is hidden from subscribers and that places orders for them automatically, through several brokers. How can this be done compliantly?

### Plan

1. The research analyst must first register as an Algo Provider with the stock exchange and obtain a unique Vendor Code before offering any black-box algo (logic hidden from subscribers) to clients.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "any RA wishing to deploy any Black Box Algo shall be required to become an Algo Provider before being able to provide a Black Box Algo." -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "The facility of algo trading shall be provided by the broker only after obtaining requisite permission of the stock exchange for each algo." -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "Algo providers and brokers may share the subscription charges and brokerage collected from the client. However, prominent and complete disclosures of all the ch" -> **verified on page**
2. The research analyst must register as a Research Analyst with SEBI and maintain a detailed research report for each black-box algo, confirming to the exchange that the report is maintained. The RA certificate must be renewed before expiry and communicated to the exchange, else the algo is deemed surrendered.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p5: "Register as a Research Analyst and maintain a detailed research report for each such algo and confirm to the exchanges that such report has been maintained." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p8: "they shall renew their RA certificate prior to expiry and communicate the updated certificate to the Exchange else the Algo registered under "Blackbox" category" -> **verified on page**
3. The research analyst must not host the black-box algo on its own servers or on the servers of any third-party RA. Instead, the algo must be hosted on the Trading Member's (broker's) server, and all order messages must originate from the broker's server.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "any RA wishing to deploy any Black Box Algo shall be required to become an Algo Provider before being able to provide a Black Box Algo." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "In all the above cases, a detailed agreement with respect to confidentiality clauses, non-disclosure agreements, encrypted submissions etc. needs to be entered " -> **verified on page**
4. The research analyst must enter into a detailed agreement with each broker and the client, including confidentiality clauses, non-disclosure agreements, and encrypted submissions, before providing the algo through that broker.
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "In all the above cases, a detailed agreement with respect to confidentiality clauses, non-disclosure agreements, encrypted submissions etc. needs to be entered " -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p1: "Definition of an algo order - As per the above SEBI circular "Algo orders" are orders generated using automated execution logic." -> **verified on page**
5. The research analyst must ensure that each algo strategy is registered with the stock exchange through the broker before it is offered to any client. Any change in the algo logic requires registering the algo as a fresh algo with the exchange.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "The facility of algo trading shall be provided by the broker only after obtaining requisite permission of the stock exchange for each algo." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p9: "members will be allowed to provide algorithmic trading to clients through a new category "Client Direct API" and members will need to register each algo with th" -> **verified on page**
6. The research analyst must ensure that all orders generated by the algo are tagged with the unique algo identifier provided by the exchange, and that the algo is used only for the client's own trades, not for transactions on behalf of any other person/entity.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "The facility of algo trading shall be provided by the broker only after obtaining requisite permission of the stock exchange for each algo." -> **verified on page**
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that API/ALGO PROVIDER facility provided by the Broker is used only to execute the trades of the client and shall not be used for transa" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p39: "All Algorithmic orders emanating from the system to be tagged with the 15-digit NNF code and unique algo identifier" -> **verified on page**
7. The research analyst must ensure that the algo does not place market orders in the equity segment, and does not place IOC or market orders in the commodity segment. The algo must also not take liquidity away from the market.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Algo orders with order type as Market Order are not permitted" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Algo orders with order type as Market Order are not permitted." -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p54: "The penalty structure will be applicable for only those members who have placed 10,000 orders or more in a day." -> **verified on page**
8. The research analyst must ensure that the algo is routed through the broker's electronic/automated risk management system, which validates quantity limits, price range checks, order value, and other risk parameters at both order-level and client-level.
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p14: "The broker shall ensure that all orders received from API are routed through electronic/automated risk management systems of the broker to carry out appropriate" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p48: "Trading member shall ensure that all algorithmic orders are routed through electronic / automated risk management system and meets the minimum levels of risk co" -> **verified on page**
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client acknowledges that all orders placed by them through the API/ALGO PROVIDER facility would be validated by the risk management system of the broker." -> **verified on page**
9. The research analyst must not provide static IP access to any retail client. The algo must be hosted on the broker's server, and the static IP used must be that of the broker's server, not the client's.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members and Algo Providers must not, under any circumstances, provide Static IP access to retail clients who do not fall under the category of 'Tech-sav" -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Algo orders with order type as Market Order are not permitted" -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Static IP is intended only for 'Tech-savvy Retail Investors' who develop their own algos using programming knowledge" -> **verified on page**
10. The research analyst must ensure that the broker performs due diligence before onboarding the analyst as an empanelled Algo Provider, and that the broker remains fully responsible and liable for all orders emanating through the API/algo provider systems.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "Algo providers and brokers may share the subscription charges and brokerage collected from the client. However, prominent and complete disclosures of all the ch" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "The broker shall be fully responsible and liable for all orders emanating through their API /Algo Provider systems." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "Brokers shall be solely responsible for handling investor grievances related to algo trading and the monitoring of APIs for prohibited activities." -> **verified on page**
11. The research analyst must ensure that the algo is subject to system audit, cyber security, VAPT, and inspection requirements, and that the broker carries out periodic system audits of the algo provider's systems and submits certificates to the exchange.
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "All the provisions of system audit, cyber security, VAPT and inspection related requirements would be applicable to all algos including Retail algos." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "The broker shall be fully responsible and liable for all orders emanating through their API /Algo Provider systems." -> **verified on page**
12. The research analyst must ensure that the algo is not used for market misconduct, insider trading, or market manipulation, and that the broker has the right to shut down the facility and remove orders if the algo is suspected dysfunctional.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that new algorithms and changes to existing approved algorithms are not used through the API/ALGO PROVIDER facility without prior approv" -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p125: "The investment manager shall provide the names of authorized individual users to the broker prior to placing DMA orders." -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p120: "The client/investment manager client shall not use or allow the use of DMA facility to engage in any form of market misconduct including insider trading and mar" -> **verified on page**

### Not allowed

1. The research analyst cannot host the black-box algo on its own servers or on the servers of any third-party RA. The scenario implies the analyst wants to sell a strategy whose logic is hidden and that places orders automatically, which would require hosting the algo on the analyst's or another RA's infrastructure.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p2: "any RA wishing to deploy any Black Box Algo shall be required to become an Algo Provider before being able to provide a Black Box Algo." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 08_NSE_2025-09-19_Corrigendum.pdf p2: "Such products operate solely through the APIs made available by Trading Members, and their functionality is limited to what is permitted by such APIs." -> **verified on page**
2. The research analyst cannot provide static IP access to retail clients. The scenario involves selling a strategy to subscribers, and if the analyst or broker provides static IPs to retail clients, that is prohibited.
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p2: "Trading Members and Algo Providers must not, under any circumstances, provide Static IP access to retail clients who do not fall under the category of 'Tech-sav" -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Static IP is intended only for 'Tech-savvy Retail Investors' who develop their own algos using programming knowledge" -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Algo orders with order type as Market Order are not permitted" -> **verified on page**
3. The research analyst cannot place market orders in the equity segment, or IOC/market orders in the commodity segment. The scenario involves automated order placement, and if the algo uses these order types, it is prohibited.
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Algo orders with order type as Market Order are not permitted" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p40: "Algo orders with order type as Market Order are not permitted." -> **verified on page**
   - 16_SEBI_2026-06_Trading-Software-and-2FA.pdf p54: "The penalty structure will be applicable for only those members who have placed 10,000 orders or more in a day." -> **verified on page**
4. The research analyst cannot use the algo for transactions on behalf of any other person/entity. The scenario involves selling a strategy to subscribers, but the analyst cannot use the API/algo facility to place orders for others.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that API/ALGO PROVIDER facility provided by the Broker is used only to execute the trades of the client and shall not be used for transa" -> **verified on page**
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that new algorithms and changes to existing approved algorithms are not used through the API/ALGO PROVIDER facility without prior approv" -> **verified on page**
5. The research analyst cannot provide the algo without prior exchange approval for each algo and for any changes to the algo logic. The scenario implies the analyst wants to sell a strategy, but if the algo is not registered with the exchange, it is prohibited.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "The facility of algo trading shall be provided by the broker only after obtaining requisite permission of the stock exchange for each algo." -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p15: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that new algorithms and changes to existing approved algorithms are not used through the API/ALGO PROVIDER facility without prior approv" -> **verified on page**

### Open questions

1. Can a SEBI-registered Research Analyst, who is not a broker, legally provide automated order execution services to subscribers under the SEBI Research Analyst regulations, or does this require a separate broker license?

## s03 (not_allowed)

**Scenario:** A fintech app with no SEBI registration wants to place orders for its users through a broker's API using one shared API key. Is this possible, and if not, what is the nearest compliant setup?

### Plan

1. Do not use a single shared API key for multiple users. The broker must issue a unique vendor-client-specific API key and whitelisted static IP for each end user (investor) to ensure identification and traceability.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p6: "Brokers shall be required to put in place system, processes and policies to ensure that open APIs are not permitted, and access is being provided only through a" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
2. Ensure the fintech app is empanelled as an Algo Provider with the stock exchange before it can place algo orders through a broker's API. The broker must deal only with empanelled algo providers and must conduct due diligence before onboarding.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "through API, shall require to be empaneled with Exchanges in a manner as stipulated by Exchanges. b) Exchanges shall specify the empanelment criteria for the al" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p1: "any Algo Provider, providing the facility to place algo orders with Brokers through API, shall require to be empanelled with Exchanges" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p47: "Trading Member to deal with only empanelled algo providers only and handle all related complaints" -> **verified on page**
3. Enter into a formal agreement between the broker, the fintech app (as Algo Provider), and each client, including confidentiality clauses, non-disclosure agreements, and encrypted submissions.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "a detailed agreement with respect to confidentiality clauses, non-disclosure agreements, encrypted submissions etc. needs to be entered between the concerned pa" -> **verified on page**
4. Ensure that all algo strategies provided by the fintech app are hosted on the broker's cloud servers/environment, and that order messages originate from the broker's server.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "The broker shall be fully responsible and liable for all orders emanating through their API /Algo Provider systems. It shall be the responsibility of the broker" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Retail Algo framework was implemented with effect from April 1, 2026. As per Exchange Circular Ref. No. NSE/INVG/69255 dated July 22, 2025 (Annexure I, Para" -> **verified on page**
5. Ensure that the broker's server routing API/Algo Provider orders to the exchange trading system is located in India, and that no data flows beyond the broker's servers for confidentiality.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p45: "The trading member should ensure sound audit trail for all API /Algo Provider orders and trades and be able to provide identification of actual user-id for all " -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
6. Ensure that each algo strategy is registered with the stock exchange and obtains prior approval before use. Any modification or change to an approved algo must also be approved by the exchange.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that new algorithms and changes to existing approved algorithms are not used through the API/ALGO PROVIDER facility without prior approv" -> **verified on page**
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p3: "Brokers shall be solely responsible for handling investor grievances related to algo trading and the monitoring of APIs for prohibited activities." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p47: "The facility of algo trading shall be provided by the broker only after obtaining requisite permission of the stock exchange for each algo" -> **verified on page**
7. Ensure that all algo orders are tagged with a unique identifier provided by the Stock Exchange, and that orders below the 10 OPS threshold are tagged with generic algo ID '99999' and 13th digit '0' (or '2' or '4' for Client Direct API).
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p2: "All algo orders originating/flowing through Application Programming Interface (API) extended by brokers to algo providers, shall be tagged with a unique identif" -> **verified on page**
   - 09_NSE_2025-11-03_Retail-Algo-FAQ.pdf p3: "Client static IP is required only in case of Tech savvy Investor using API." -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p45: "For orders being sent beyond 10 OPS, members are required to register the algos developed by clients as per process detailed above, for which unique algo id sha" -> **verified on page**
8. Ensure that the fintech app does not execute trades on behalf of multiple users through a single client account. Each client must have their own API facility used only for their own trades, and the app must not be used for transactions on behalf of any other person/entity.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that API/ALGO PROVIDER facility provided by the Broker is used only to execute the trades of the client and shall not be used for transa" -> **verified on page**
9. Ensure that the broker maintains a sound audit trail for all API/Algo Provider orders and trades, including identification of actual user-id, and retains audit trail data for at least 5 years.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p45: "The trading member should ensure sound audit trail for all API /Algo Provider orders and trades and be able to provide identification of actual user-id for all " -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p5: "The broker should ensure sound audit trail for all IBT / STWT / Client API /Vendor API orders and trades and be able to provide identification of actual user an" -> **verified on page**
10. Ensure that the broker conducts a systems audit of the API/Algo Provider systems and software periodically as specified by the exchange, and submits the certificate to the exchange. Also, the broker must subject its algorithmic trading system to a system audit every six months.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "The broker shall be fully responsible and liable for all orders emanating through their API /Algo Provider systems. It shall be the responsibility of the broker" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "subject their algorithmic trading system to a system audit every six months" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "A systems audit of the API /Algo Provider systems and software shall be periodically carried out by the broker as may be specified by the exchange and certifica" -> **verified on page**

### Not allowed

1. Using a single shared API key for multiple users of the fintech app.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p6: "Brokers shall be required to put in place system, processes and policies to ensure that open APIs are not permitted, and access is being provided only through a" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
2. The fintech app placing orders through the broker's API without being empanelled as an Algo Provider with the stock exchange.
   - 01_SEBI_2025-02-04_Retail-Algo-Framework.pdf p4: "through API, shall require to be empaneled with Exchanges in a manner as stipulated by Exchanges. b) Exchanges shall specify the empanelment criteria for the al" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p1: "any Algo Provider, providing the facility to place algo orders with Brokers through API, shall require to be empanelled with Exchanges" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p47: "Trading Member to deal with only empanelled algo providers only and handle all related complaints" -> **verified on page**
3. The fintech app hosting its algo strategies on its own servers or outside the broker's infrastructure.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "The broker shall be fully responsible and liable for all orders emanating through their API /Algo Provider systems. It shall be the responsibility of the broker" -> **verified on page**
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p52: "all the strategies shall be run on the brokers servers. The order messages shall be originated from brokers server." -> **verified on page**
   - 12_NSE_2026-11-20_Static-IP-Undertaking.pdf p1: "The Retail Algo framework was implemented with effect from April 1, 2026. As per Exchange Circular Ref. No. NSE/INVG/69255 dated July 22, 2025 (Annexure I, Para" -> **verified on page**
4. The fintech app executing trades on behalf of multiple users through a single client account or using the API for transactions on behalf of any other person/entity.
   - 07_NSE_2025-07-22_Annexure-9_Client-Terms.docx p1: "The client shall ensure that API/ALGO PROVIDER facility provided by the Broker is used only to execute the trades of the client and shall not be used for transa" -> **verified on page**
5. Using open APIs or allowing access without a unique vendor-client-specific API key and whitelisted static IP.
   - 11_NSE_2026-04-30_Trading-Software-Circular.pdf p46: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**
   - 03_NSE_2025-05-05_Implementation-Standards.pdf p6: "Brokers shall be required to put in place system, processes and policies to ensure that open APIs are not permitted, and access is being provided only through a" -> **verified on page**
   - 05_NSE_2025-07-22_Annexure-I_Operational-Modalities.pdf p12: "Trading Member shall not permit open APIs and allow access only through a unique vendor client specific API key and static IP whitelisted by the broker to ensur" -> **verified on page**

### Open questions

1. Could not be substantiated from the documents: Ensure that the broker's risk management system validates all orders placed through the API/Algo Provider facility, including pre-trade RMS checks at both order-level and client-level. (because: NSE circular 07 (in force) states that all orders placed through the API/ALGO PROVIDER facility would be 
2. Could not be substantiated from the documents: Ensure that the broker uses OAuth or SEBI-mandated 2FA based authentication for API access, and that all other authentication mechanisms are discontinued. (because: NSE circular 11 (in force) and NSE circular 05 (as amended) require trading members to have OAuth (Open Authentication) / SEBI mandated

**Quote check:** 122 of 122 quotes found on the cited page.