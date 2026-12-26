"""Global MNC Master Database & Priority Classification Engine for CareerOS V2."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from job_utils import fix_mojibake

PRIORITY_ORDER = {"P0": 5, "P1": 4, "P2": 3, "P3": 2, "P4": 1}

CATEGORIES = (
    "A. Global Big Tech",
    "B. Enterprise Software & Cloud",
    "C. Finance, Banking & FinTech",
    "D. Hardware, Semiconductor & Electronics",
    "E. Consulting & IT Services",
    "F. Global Internet & Consumer Technology",
    "G. Cybersecurity & Infrastructure",
    "H. Engineering, Healthcare & Life Sciences",
    "I. Major Indian Technology Companies",
    "Startups & High-Growth Tech",
    "Verified Employers",
)


def _slug_domain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower()) + ".com"


def _entry(
    name: str,
    category: str,
    priority: str,
    is_mnc: bool,
    domain: str = "",
    portal: str = "",
    aliases: tuple[str, ...] = (),
) -> dict:
    dom = domain or _slug_domain(name)
    return {
        "company_key": re.sub(r"[^a-z0-9]+", " ", name.lower()).strip(),
        "company_name": name,
        "category": category,
        "priority_tier": priority,
        "is_mnc": 1 if is_mnc else 0,
        "domain": dom,
        "career_portal_url": portal or f"https://www.{dom}/careers",
        "aliases": aliases,
    }


MNC_MASTER_CATALOG: tuple[dict, ...] = (
    # ================= A. Global Big Tech =================
    _entry("Google", "A. Global Big Tech", "P0", True, "google.com", "https://www.google.com/about/careers/applications/", ("google", "alphabet inc", "waymo", "deepmind")),
    _entry("Microsoft", "A. Global Big Tech", "P0", True, "microsoft.com", "https://careers.microsoft.com/", ("microsoft", "microsoft india")),
    _entry("Amazon", "A. Global Big Tech", "P0", True, "amazon.com", "https://www.amazon.jobs/", ("amazon", "aws", "amazon development centre")),
    _entry("Apple", "A. Global Big Tech", "P0", True, "apple.com", "https://jobs.apple.com/en-in/search", ("apple", "apple india")),
    _entry("Meta", "A. Global Big Tech", "P0", True, "meta.com", "https://www.metacareers.com/", ("meta", "facebook", "instagram", "whatsapp")),
    _entry("Netflix", "A. Global Big Tech", "P0", True, "netflix.com", "https://jobs.netflix.com/", ("netflix",)),
    _entry("Adobe", "A. Global Big Tech", "P0", True, "adobe.com", "https://careers.adobe.com/", ("adobe", "adobe systems")),
    _entry("Oracle", "A. Global Big Tech", "P0", True, "oracle.com", "https://careers.oracle.com/", ("oracle", "oracle india", "oracle cerner")),
    _entry("IBM", "A. Global Big Tech", "P0", True, "ibm.com", "https://www.ibm.com/careers", ("ibm", "international business machines", "ibm india")),
    _entry("Cisco", "A. Global Big Tech", "P0", True, "cisco.com", "https://jobs.cisco.com/", ("cisco", "cisco systems")),
    _entry("NVIDIA", "A. Global Big Tech", "P0", True, "nvidia.com", "https://www.nvidia.com/en-us/about-nvidia/careers/", ("nvidia",)),
    _entry("Intel", "A. Global Big Tech", "P0", True, "intel.com", "https://jobs.intel.com/", ("intel", "intel corporation", "intel technology india")),
    _entry("AMD", "A. Global Big Tech", "P0", True, "amd.com", "https://careers.amd.com/", ("amd", "advanced micro devices")),
    _entry("Qualcomm", "A. Global Big Tech", "P0", True, "qualcomm.com", "https://careers.qualcomm.com/", ("qualcomm",)),

    # ================= B. Enterprise Software & Cloud =================
    _entry("Salesforce", "B. Enterprise Software & Cloud", "P1", True, "salesforce.com", "https://careers.salesforce.com/", ("salesforce",)),
    _entry("ServiceNow", "B. Enterprise Software & Cloud", "P1", True, "servicenow.com", "https://careers.servicenow.com/", ("servicenow",)),
    _entry("SAP", "B. Enterprise Software & Cloud", "P1", True, "sap.com", "https://jobs.sap.com/", ("sap", "sap labs", "sap india")),
    _entry("Workday", "B. Enterprise Software & Cloud", "P1", True, "workday.com", "https://www.workday.com/en-us/company/careers.html", ("workday",)),
    _entry("Atlassian", "B. Enterprise Software & Cloud", "P1", True, "atlassian.com", "https://www.atlassian.com/company/careers", ("atlassian",)),
    _entry("Red Hat", "B. Enterprise Software & Cloud", "P1", True, "redhat.com", "https://www.redhat.com/en/jobs", ("red hat", "redhat")),
    _entry("GitHub", "B. Enterprise Software & Cloud", "P1", True, "github.com", "https://github.com/about/careers", ("github",)),
    _entry("GitLab", "B. Enterprise Software & Cloud", "P1", True, "gitlab.com", "https://about.gitlab.com/jobs/", ("gitlab",)),
    _entry("Cloudflare", "B. Enterprise Software & Cloud", "P1", True, "cloudflare.com", "https://www.cloudflare.com/careers/jobs/", ("cloudflare",)),
    _entry("Datadog", "B. Enterprise Software & Cloud", "P1", True, "datadoghq.com", "https://careers.datadoghq.com/", ("datadog",)),
    _entry("Snowflake", "B. Enterprise Software & Cloud", "P1", True, "snowflake.com", "https://careers.snowflake.com/", ("snowflake",)),
    _entry("Databricks", "B. Enterprise Software & Cloud", "P1", True, "databricks.com", "https://www.databricks.com/company/careers", ("databricks",)),
    _entry("MongoDB", "B. Enterprise Software & Cloud", "P1", True, "mongodb.com", "https://www.mongodb.com/careers", ("mongodb",)),
    _entry("Elastic", "B. Enterprise Software & Cloud", "P1", True, "elastic.co", "https://www.elastic.co/about/careers", ("elastic",)),
    _entry("Confluent", "B. Enterprise Software & Cloud", "P1", True, "confluent.io", "https://careers.confluent.io/", ("confluent",)),
    _entry("HashiCorp", "B. Enterprise Software & Cloud", "P1", True, "hashicorp.com", "https://www.hashicorp.com/careers", ("hashicorp",)),

    # ================= C. Finance, Banking & FinTech =================
    _entry("JPMorgan Chase", "C. Finance, Banking & FinTech", "P0", True, "jpmorganchase.com", "https://careers.jpmorgan.com/", ("jpmorgan", "jpmorgan chase", "j.p. morgan", "jpmc")),
    _entry("Goldman Sachs", "C. Finance, Banking & FinTech", "P0", True, "goldmansachs.com", "https://www.goldmansachs.com/careers", ("goldman sachs",)),
    _entry("Morgan Stanley", "C. Finance, Banking & FinTech", "P0", True, "morganstanley.com", "https://morganstanley.eightfold.ai/careers", ("morgan stanley",)),
    _entry("Barclays", "C. Finance, Banking & FinTech", "P0", True, "barclays.com", "https://search.jobs.barclays/", ("barclays",)),
    _entry("Deutsche Bank", "C. Finance, Banking & FinTech", "P0", True, "db.com", "https://careers.db.com/", ("deutsche bank",)),
    _entry("HSBC", "C. Finance, Banking & FinTech", "P0", True, "hsbc.com", "https://www.hsbc.com/careers", ("hsbc",)),
    _entry("Wells Fargo", "C. Finance, Banking & FinTech", "P0", True, "wellsfargo.com", "https://www.wellsfargojobs.com/", ("wells fargo",)),
    _entry("Citi", "C. Finance, Banking & FinTech", "P0", True, "citigroup.com", "https://jobs.citi.com/", ("citi", "citibank", "citigroup", "citicorp")),
    _entry("BlackRock", "C. Finance, Banking & FinTech", "P0", True, "blackrock.com", "https://careers.blackrock.com/", ("blackrock",)),
    _entry("Fidelity", "C. Finance, Banking & FinTech", "P1", True, "fidelity.com", "https://jobs.fidelity.com/", ("fidelity", "fidelity investments")),
    _entry("Bloomberg", "C. Finance, Banking & FinTech", "P1", True, "bloomberg.com", "https://www.bloomberg.com/company/what-we-do/careers/", ("bloomberg",)),
    _entry("Visa", "C. Finance, Banking & FinTech", "P0", True, "visa.com", "https://corporate.visa.com/en/careers.html", ("visa",)),
    _entry("Mastercard", "C. Finance, Banking & FinTech", "P0", True, "mastercard.com", "https://careers.mastercard.com/", ("mastercard",)),
    _entry("PayPal", "C. Finance, Banking & FinTech", "P0", True, "paypal.com", "https://paypal.eightfold.ai/careers", ("paypal",)),
    _entry("Stripe", "C. Finance, Banking & FinTech", "P0", True, "stripe.com", "https://stripe.com/jobs", ("stripe",)),
    _entry("Block", "C. Finance, Banking & FinTech", "P1", True, "block.xyz", "https://block.xyz/careers", ("block", "square", "cash app")),
    _entry("Wise", "C. Finance, Banking & FinTech", "P1", True, "wise.com", "https://wise.jobs/", ("wise", "transferwise")),
    _entry("Revolut", "C. Finance, Banking & FinTech", "P1", True, "revolut.com", "https://www.revolut.com/careers/", ("revolut",)),
    _entry("Adyen", "C. Finance, Banking & FinTech", "P1", True, "adyen.com", "https://careers.adyen.com/", ("adyen",)),
    _entry("BNY", "C. Finance, Banking & FinTech", "P0", True, "bny.com", "https://eofe.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/BNY-Careers/jobs", ("bny", "bny mellon", "bank of new york")),
    _entry("Capital One", "C. Finance, Banking & FinTech", "P1", True, "capitalone.com", "https://www.capitalonecareers.com/", ("capital one",)),
    _entry("American Express", "C. Finance, Banking & FinTech", "P0", True, "americanexpress.com", "https://www.americanexpress.com/en-us/careers/", ("american express", "amex")),

    # ================= D. Hardware, Semiconductor & Electronics =================
    _entry("Samsung", "D. Hardware, Semiconductor & Electronics", "P0", True, "samsung.com", "https://www.samsung.com/in/about-us/careers/", ("samsung", "samsung r&d", "samsung semiconductor")),
    _entry("Dell", "D. Hardware, Semiconductor & Electronics", "P0", True, "dell.com", "https://jobs.dell.com/", ("dell", "dell technologies")),
    _entry("HP", "D. Hardware, Semiconductor & Electronics", "P1", True, "hp.com", "https://jobs.hp.com/", ("hp", "hp inc")),
    _entry("HPE", "D. Hardware, Semiconductor & Electronics", "P1", True, "hpe.com", "https://careers.hpe.com/", ("hpe", "hewlett packard enterprise")),
    _entry("Broadcom", "D. Hardware, Semiconductor & Electronics", "P0", True, "broadcom.com", "https://www.broadcom.com/company/careers", ("broadcom", "vmware by broadcom")),
    _entry("Bosch", "D. Hardware, Semiconductor & Electronics", "P0", True, "bosch.com", "https://www.bosch.in/careers/", ("bosch", "bosch india", "bosch global software", "bgsw")),
    _entry("Siemens", "D. Hardware, Semiconductor & Electronics", "P0", True, "siemens.com", "https://jobs.siemens.com/", ("siemens", "siemens technology")),
    _entry("Schneider Electric", "D. Hardware, Semiconductor & Electronics", "P1", True, "se.com", "https://www.se.com/ww/en/about-us/careers/overview.jsp", ("schneider electric",)),
    _entry("Honeywell", "D. Hardware, Semiconductor & Electronics", "P1", True, "honeywell.com", "https://careers.honeywell.com/", ("honeywell",)),
    _entry("ABB", "D. Hardware, Semiconductor & Electronics", "P1", True, "abb.com", "https://careers.abb/", ("abb", "abb india")),
    _entry("Ericsson", "D. Hardware, Semiconductor & Electronics", "P1", True, "ericsson.com", "https://jobs.ericsson.com/", ("ericsson",)),
    _entry("Nokia", "D. Hardware, Semiconductor & Electronics", "P1", True, "nokia.com", "https://www.nokia.com/about-us/careers/", ("nokia",)),
    _entry("Lenovo", "D. Hardware, Semiconductor & Electronics", "P1", True, "lenovo.com", "https://jobs.lenovo.com/", ("lenovo",)),
    _entry("Sony", "D. Hardware, Semiconductor & Electronics", "P0", True, "sony.com", "https://www.sony.com/en/SonyInfo/Jobs/", ("sony", "sony india software")),
    _entry("Panasonic", "D. Hardware, Semiconductor & Electronics", "P1", True, "panasonic.com", "https://careers.na.panasonic.com/", ("panasonic",)),
    _entry("Micron", "D. Hardware, Semiconductor & Electronics", "P1", True, "micron.com", "https://micron.eightfold.ai/careers", ("micron", "micron technology")),
    _entry("ASML", "D. Hardware, Semiconductor & Electronics", "P1", True, "asml.com", "https://www.asml.com/en/careers", ("asml",)),
    _entry("Arm", "D. Hardware, Semiconductor & Electronics", "P1", True, "arm.com", "https://careers.arm.com/", ("arm", "arm ltd", "arm embedded")),
    _entry("Marvell", "D. Hardware, Semiconductor & Electronics", "P1", True, "marvell.com", "https://www.marvell.com/company/careers.html", ("marvell", "marvell technology")),
    _entry("Texas Instruments", "D. Hardware, Semiconductor & Electronics", "P1", True, "ti.com", "https://careers.ti.com/", ("texas instruments",)),

    # ================= E. Consulting & IT Services =================
    _entry("Accenture", "E. Consulting & IT Services", "P0", True, "accenture.com", "https://www.accenture.com/in-en/careers", ("accenture",)),
    _entry("Deloitte", "E. Consulting & IT Services", "P0", True, "deloitte.com", "https://www2.deloitte.com/ui/en/careers/careers.html", ("deloitte",)),
    _entry("EY", "E. Consulting & IT Services", "P0", True, "ey.com", "https://careers.ey.com/", ("ey", "ernst young", "ernst & young")),
    _entry("PwC", "E. Consulting & IT Services", "P0", True, "pwc.com", "https://www.pwc.in/careers.html", ("pwc", "pricewaterhousecoopers")),
    _entry("KPMG", "E. Consulting & IT Services", "P0", True, "kpmg.com", "https://kpmg.com/in/en/home/careers.html", ("kpmg",)),
    _entry("Capgemini", "E. Consulting & IT Services", "P0", True, "capgemini.com", "https://www.capgemini.com/careers/", ("capgemini",)),
    _entry("Cognizant", "E. Consulting & IT Services", "P0", True, "cognizant.com", "https://careers.cognizant.com/in/en", ("cognizant",)),
    _entry("TCS", "E. Consulting & IT Services", "P0", True, "tcs.com", "https://www.tcs.com/careers", ("tcs", "tata consultancy services")),
    _entry("Infosys", "E. Consulting & IT Services", "P0", True, "infosys.com", "https://www.infosys.com/careers/", ("infosys",)),
    _entry("Wipro", "E. Consulting & IT Services", "P0", True, "wipro.com", "https://careers.wipro.com/", ("wipro",)),
    _entry("HCLTech", "E. Consulting & IT Services", "P0", True, "hcltech.com", "https://www.hcltech.com/careers", ("hcltech", "hcl technologies", "hcl")),
    _entry("Tech Mahindra", "E. Consulting & IT Services", "P1", True, "techmahindra.com", "https://careers.techmahindra.com/", ("tech mahindra",)),
    _entry("LTIMindtree", "E. Consulting & IT Services", "P1", True, "ltimindtree.com", "https://www.ltimindtree.com/careers/", ("ltimindtree", "mindtree")),
    _entry("Mphasis", "E. Consulting & IT Services", "P1", True, "mphasis.com", "https://careers.mphasis.com/", ("mphasis",)),
    _entry("Persistent Systems", "E. Consulting & IT Services", "P1", True, "persistent.com", "https://www.persistent.com/careers/", ("persistent systems", "persistent")),
    _entry("GlobalLogic", "E. Consulting & IT Services", "P1", True, "globallogic.com", "https://www.globallogic.com/careers/", ("globallogic",)),
    _entry("EPAM Systems", "E. Consulting & IT Services", "P1", True, "epam.com", "https://www.epam.com/careers", ("epam systems", "epam")),
    _entry("CGI", "E. Consulting & IT Services", "P1", True, "cgi.com", "https://www.cgi.com/en/careers", ("cgi", "cgi india")),
    _entry("DXC Technology", "E. Consulting & IT Services", "P1", True, "dxc.com", "https://careers.dxc.com/", ("dxc technology", "dxc")),
    _entry("NTT DATA", "E. Consulting & IT Services", "P1", True, "nttdata.com", "https://careers.nttdata.com/", ("ntt data",)),

    # ================= F. Global Internet & Consumer Technology =================
    _entry("Uber", "F. Global Internet & Consumer Technology", "P0", True, "uber.com", "https://www.uber.com/global/en/careers/", ("uber",)),
    _entry("Airbnb", "F. Global Internet & Consumer Technology", "P0", True, "airbnb.com", "https://careers.airbnb.com/", ("airbnb",)),
    _entry("Spotify", "F. Global Internet & Consumer Technology", "P1", True, "spotify.com", "https://www.lifeatspotify.com/", ("spotify",)),
    _entry("Booking Holdings", "F. Global Internet & Consumer Technology", "P1", True, "bookingholdings.com", "https://jobs.booking.com/", ("booking holdings", "booking.com", "booking com")),
    _entry("Expedia", "F. Global Internet & Consumer Technology", "P1", True, "expediagroup.com", "https://careers.expediagroup.com/", ("expedia", "expedia group")),
    _entry("eBay", "F. Global Internet & Consumer Technology", "P1", True, "ebay.com", "https://jobs.ebayinc.com/", ("ebay",)),
    _entry("Walmart Global Tech", "F. Global Internet & Consumer Technology", "P0", True, "walmart.com", "https://careers.walmart.com/technology", ("walmart", "walmart global tech")),
    _entry("Tesla", "F. Global Internet & Consumer Technology", "P0", True, "tesla.com", "https://www.tesla.com/careers", ("tesla",)),
    _entry("ByteDance", "F. Global Internet & Consumer Technology", "P0", True, "bytedance.com", "https://jobs.bytedance.com/", ("bytedance",)),
    _entry("TikTok", "F. Global Internet & Consumer Technology", "P0", True, "tiktok.com", "https://careers.tiktok.com/", ("tiktok",)),
    _entry("Tencent", "F. Global Internet & Consumer Technology", "P0", True, "tencent.com", "https://careers.tencent.com/", ("tencent",)),
    _entry("Alibaba", "F. Global Internet & Consumer Technology", "P0", True, "alibaba.com", "https://talent.alibaba.com/", ("alibaba", "alibaba group")),
    _entry("Huawei", "F. Global Internet & Consumer Technology", "P0", True, "huawei.com", "https://career.huawei.com/", ("huawei",)),
    _entry("Xiaomi", "F. Global Internet & Consumer Technology", "P1", True, "mi.com", "https://xiaomi.jobs.feishu.cn/", ("xiaomi",)),
    _entry("Rakuten", "F. Global Internet & Consumer Technology", "P1", True, "rakuten.com", "https://rakuten.careers/", ("rakuten",)),
    _entry("LinkedIn", "F. Global Internet & Consumer Technology", "P0", True, "linkedin.com", "https://careers.linkedin.com/", ("linkedin",)),
    _entry("Zoom", "F. Global Internet & Consumer Technology", "P1", True, "zoom.us", "https://careers.zoom.us/", ("zoom", "zoom video communications")),
    _entry("Dropbox", "F. Global Internet & Consumer Technology", "P1", True, "dropbox.com", "https://jobs.dropbox.com/", ("dropbox",)),
    _entry("Shopify", "F. Global Internet & Consumer Technology", "P1", True, "shopify.com", "https://www.shopify.com/careers", ("shopify",)),
    _entry("HubSpot", "F. Global Internet & Consumer Technology", "P1", True, "hubspot.com", "https://www.hubspot.com/careers", ("hubspot",)),
    _entry("Twilio", "F. Global Internet & Consumer Technology", "P1", True, "twilio.com", "https://www.twilio.com/en-us/company/jobs", ("twilio",)),
    _entry("Grab", "F. Global Internet & Consumer Technology", "P1", True, "grab.com", "https://www.grab.careers/en/", ("grab",)),
    _entry("Sea Group", "F. Global Internet & Consumer Technology", "P1", True, "sea.com", "https://career.sea.com/", ("sea group",)),
    _entry("OpenAI", "F. Global Internet & Consumer Technology", "P1", True, "openai.com", "https://openai.com/careers/", ("openai",)),

    # ================= G. Cybersecurity & Infrastructure =================
    _entry("Palo Alto Networks", "G. Cybersecurity & Infrastructure", "P1", True, "paloaltonetworks.com", "https://jobs.paloaltonetworks.com/", ("palo alto networks",)),
    _entry("Fortinet", "G. Cybersecurity & Infrastructure", "P1", True, "fortinet.com", "https://www.fortinet.com/corporate/careers", ("fortinet",)),
    _entry("CrowdStrike", "G. Cybersecurity & Infrastructure", "P1", True, "crowdstrike.com", "https://www.crowdstrike.com/careers/", ("crowdstrike",)),
    _entry("Zscaler", "G. Cybersecurity & Infrastructure", "P1", True, "zscaler.com", "https://www.zscaler.com/careers", ("zscaler",)),
    _entry("Okta", "G. Cybersecurity & Infrastructure", "P1", True, "okta.com", "https://www.okta.com/company/careers/", ("okta",)),
    _entry("Akamai", "G. Cybersecurity & Infrastructure", "P1", True, "akamai.com", "https://www.akamai.com/careers", ("akamai", "akamai technologies")),
    _entry("F5", "G. Cybersecurity & Infrastructure", "P1", True, "f5.com", "https://www.f5.com/company/careers", ("f5", "f5 networks")),
    _entry("Equinix", "G. Cybersecurity & Infrastructure", "P1", True, "equinix.com", "https://careers.equinix.com/", ("equinix",)),
    _entry("DigitalOcean", "G. Cybersecurity & Infrastructure", "P1", True, "digitalocean.com", "https://www.digitalocean.com/careers", ("digitalocean",)),
    _entry("Fastly", "G. Cybersecurity & Infrastructure", "P1", True, "fastly.com", "https://www.fastly.com/about/careers", ("fastly",)),
    _entry("Canonical", "G. Cybersecurity & Infrastructure", "P1", True, "canonical.com", "https://canonical.com/careers", ("canonical", "ubuntu")),

    # ================= H. Engineering, Healthcare & Life Sciences =================
    _entry("GE Aerospace", "H. Engineering, Healthcare & Life Sciences", "P1", True, "geaerospace.com", "https://careers.geaerospace.com/", ("ge aerospace",)),
    _entry("GE HealthCare", "H. Engineering, Healthcare & Life Sciences", "P1", True, "gehealthcare.com", "https://careers.gehealthcare.com/", ("ge healthcare",)),
    _entry("Siemens Healthineers", "H. Engineering, Healthcare & Life Sciences", "P1", True, "siemens-healthineers.com", "https://www.siemens-healthineers.com/careers", ("siemens healthineers",)),
    _entry("Philips", "H. Engineering, Healthcare & Life Sciences", "P1", True, "philips.com", "https://www.careers.philips.com/", ("philips",)),
    _entry("Medtronic", "H. Engineering, Healthcare & Life Sciences", "P1", True, "medtronic.com", "https://jobs.medtronic.com/", ("medtronic",)),
    _entry("Thermo Fisher Scientific", "H. Engineering, Healthcare & Life Sciences", "P1", True, "thermofisher.com", "https://jobs.thermofisher.com/", ("thermo fisher", "thermo fisher scientific")),
    _entry("Roche", "H. Engineering, Healthcare & Life Sciences", "P1", True, "roche.com", "https://careers.roche.com/", ("roche",)),
    _entry("Novartis", "H. Engineering, Healthcare & Life Sciences", "P1", True, "novartis.com", "https://www.novartis.com/careers", ("novartis",)),
    _entry("Pfizer", "H. Engineering, Healthcare & Life Sciences", "P1", True, "pfizer.com", "https://www.pfizer.com/about/careers", ("pfizer",)),
    _entry("AstraZeneca", "H. Engineering, Healthcare & Life Sciences", "P1", True, "astrazeneca.com", "https://careers.astrazeneca.com/", ("astrazeneca",)),
    _entry("GSK", "H. Engineering, Healthcare & Life Sciences", "P1", True, "gsk.com", "https://www.gsk.com/en-gb/careers/", ("gsk", "glaxosmithkline")),
    _entry("Synopsys", "H. Engineering, Healthcare & Life Sciences", "P1", True, "synopsys.com", "https://www.synopsys.com/careers.html", ("synopsys",)),
    _entry("Cadence", "H. Engineering, Healthcare & Life Sciences", "P1", True, "cadence.com", "https://www.cadence.com/en_US/home/company/careers.html", ("cadence", "cadence design systems")),
    _entry("Autodesk", "H. Engineering, Healthcare & Life Sciences", "P1", True, "autodesk.com", "https://www.autodesk.com/careers", ("autodesk",)),
    _entry("Dassault Systèmes", "H. Engineering, Healthcare & Life Sciences", "P1", True, "3ds.com", "https://www.3ds.com/careers", ("dassault systemes", "dassault systèmes")),

    # ================= I. Major Indian Technology Companies =================
    _entry("Zoho", "I. Major Indian Technology Companies", "P2", False, "zoho.com", "https://www.zoho.com/careers/", ("zoho", "zoho corp")),
    _entry("Freshworks", "I. Major Indian Technology Companies", "P2", False, "freshworks.com", "https://www.freshworks.com/company/careers/", ("freshworks",)),
    _entry("Razorpay", "I. Major Indian Technology Companies", "P2", False, "razorpay.com", "https://razorpay.com/jobs/", ("razorpay",)),
    _entry("CRED", "I. Major Indian Technology Companies", "P2", False, "cred.club", "https://careers.cred.club/", ("cred",)),
    _entry("PhonePe", "I. Major Indian Technology Companies", "P2", False, "phonepe.com", "https://www.phonepe.com/careers/", ("phonepe",)),
    _entry("Groww", "I. Major Indian Technology Companies", "P2", False, "groww.in", "https://groww.in/careers", ("groww",)),
    _entry("Pine Labs", "I. Major Indian Technology Companies", "P2", False, "pinelabs.com", "https://www.pinelabs.com/careers", ("pine labs",)),
    _entry("PayU", "I. Major Indian Technology Companies", "P2", False, "payu.in", "https://corporate.payu.com/careers/", ("payu",)),
    _entry("Juspay", "I. Major Indian Technology Companies", "P2", False, "juspay.in", "https://juspay.in/careers", ("juspay",)),
    _entry("Cashfree Payments", "I. Major Indian Technology Companies", "P2", False, "cashfree.com", "https://www.cashfree.com/careers", ("cashfree", "cashfree payments")),
    _entry("BrowserStack", "I. Major Indian Technology Companies", "P2", False, "browserstack.com", "https://www.browserstack.com/careers", ("browserstack",)),
    _entry("Postman", "I. Major Indian Technology Companies", "P2", False, "postman.com", "https://www.postman.com/company/careers/", ("postman",)),
    _entry("Chargebee", "I. Major Indian Technology Companies", "P2", False, "chargebee.com", "https://www.chargebee.com/company/careers/", ("chargebee",)),
    _entry("Hasura", "I. Major Indian Technology Companies", "P2", False, "hasura.io", "https://hasura.io/careers/", ("hasura",)),
    _entry("Druva", "I. Major Indian Technology Companies", "P2", False, "druva.com", "https://www.druva.com/about/careers", ("druva",)),
    _entry("Icertis", "I. Major Indian Technology Companies", "P2", False, "icertis.com", "https://www.icertis.com/company/careers/", ("icertis",)),
    _entry("Amagi", "I. Major Indian Technology Companies", "P2", False, "amagi.com", "https://www.amagi.com/company/careers", ("amagi",)),
    _entry("Whatfix", "I. Major Indian Technology Companies", "P2", False, "whatfix.com", "https://whatfix.com/careers/", ("whatfix",)),
    _entry("Darwinbox", "I. Major Indian Technology Companies", "P2", False, "darwinbox.com", "https://darwinbox.com/careers", ("darwinbox",)),
    _entry("Kissflow", "I. Major Indian Technology Companies", "P2", False, "kissflow.com", "https://kissflow.com/careers/", ("kissflow",)),
    _entry("InMobi", "I. Major Indian Technology Companies", "P2", False, "inmobi.com", "https://www.inmobi.com/company/careers", ("inmobi",)),
    _entry("Glance", "I. Major Indian Technology Companies", "P2", False, "glance.com", "https://glance.com/careers", ("glance",)),
    _entry("Meesho", "I. Major Indian Technology Companies", "P2", False, "meesho.io", "https://www.meesho.io/jobs", ("meesho",)),
    _entry("Flipkart", "I. Major Indian Technology Companies", "P2", False, "flipkartcareers.com", "https://www.flipkartcareers.com/", ("flipkart",)),
    _entry("Myntra", "I. Major Indian Technology Companies", "P2", False, "myntra.com", "https://careers.myntra.com/", ("myntra",)),
    _entry("Swiggy", "I. Major Indian Technology Companies", "P2", False, "swiggy.com", "https://careers.swiggy.com/", ("swiggy",)),
    _entry("Zomato", "I. Major Indian Technology Companies", "P2", False, "zomato.com", "https://www.zomato.com/careers", ("zomato", "eternal")),
    _entry("Dream11", "I. Major Indian Technology Companies", "P2", False, "dreamsports.group", "https://www.dreamsports.group/careers/", ("dream11", "dream sports")),
    _entry("Urban Company", "I. Major Indian Technology Companies", "P2", False, "urbancompany.com", "https://www.urbancompany.com/careers", ("urban company",)),
    _entry("Ather Energy", "I. Major Indian Technology Companies", "P2", False, "atherenergy.com", "https://www.atherenergy.com/careers", ("ather energy", "ather")),
    _entry("Ola Electric", "I. Major Indian Technology Companies", "P2", False, "olaelectric.com", "https://www.olaelectric.com/careers", ("ola electric",)),
    _entry("Jio Platforms", "I. Major Indian Technology Companies", "P2", False, "jio.com", "https://careers.jio.com/", ("jio platforms", "reliance jio")),
    _entry("Reliance Retail", "I. Major Indian Technology Companies", "P2", False, "relianceretail.com", "https://relianceretail.com/careers.html", ("reliance retail",)),
    _entry("Tata Digital", "I. Major Indian Technology Companies", "P2", False, "tatadigital.com", "https://www.tatadigital.com/careers", ("tata digital",)),
    _entry("Tata Elxsi", "I. Major Indian Technology Companies", "P2", False, "tataelxsi.com", "https://www.tataelxsi.com/careers", ("tata elxsi",)),
    _entry("KPIT Technologies", "I. Major Indian Technology Companies", "P2", False, "kpit.com", "https://www.kpit.com/careers/", ("kpit", "kpit technologies")),
    _entry("Mastek", "I. Major Indian Technology Companies", "P2", False, "mastek.com", "https://www.mastek.com/careers/", ("mastek",)),
    _entry("Birlasoft", "I. Major Indian Technology Companies", "P2", False, "birlasoft.com", "https://www.birlasoft.com/careers", ("birlasoft",)),
    _entry("Zensar Technologies", "I. Major Indian Technology Companies", "P2", False, "zensar.com", "https://www.zensar.com/careers", ("zensar", "zensar technologies")),
    _entry("Cyient", "I. Major Indian Technology Companies", "P2", False, "cyient.com", "https://www.cyient.com/careers", ("cyient",)),
    _entry("Coforge", "I. Major Indian Technology Companies", "P2", False, "coforge.com", "https://www.coforge.com/careers", ("coforge",)),
    _entry("Hexaware", "I. Major Indian Technology Companies", "P2", False, "hexaware.com", "https://jobs.hexaware.com/", ("hexaware", "hexaware technologies")),
    _entry("Sonata Software", "I. Major Indian Technology Companies", "P2", False, "sonata-software.com", "https://www.sonata-software.com/careers", ("sonata software",)),
    _entry("Newgen Software", "I. Major Indian Technology Companies", "P2", False, "newgensoft.com", "https://newgensoft.com/company/careers/", ("newgen", "newgen software")),
    _entry("LTTS", "I. Major Indian Technology Companies", "P2", False, "ltts.com", "https://www.ltts.com/careers", ("ltts", "l&t technology services")),
    _entry("Happiest Minds", "I. Major Indian Technology Companies", "P2", False, "happiestminds.com", "https://www.happiestminds.com/careers/", ("happiest minds",)),
    _entry("UST", "I. Major Indian Technology Companies", "P2", False, "ust.com", "https://www.ust.com/en/careers", ("ust", "ust global")),
    _entry("Virtusa", "I. Major Indian Technology Companies", "P2", False, "virtusa.com", "https://www.virtusa.com/careers", ("virtusa",)),
    _entry("Amdocs", "I. Major Indian Technology Companies", "P1", True, "amdocs.com", "https://jobs.amdocs.com/", ("amdocs",)),
    _entry("ThoughtSpot", "I. Major Indian Technology Companies", "P1", True, "thoughtspot.com", "https://www.thoughtspot.com/careers", ("thoughtspot",)),
    _entry("Couchbase", "I. Major Indian Technology Companies", "P1", True, "couchbase.com", "https://www.couchbase.com/careers/", ("couchbase",)),
    _entry("Informatica", "I. Major Indian Technology Companies", "P1", True, "informatica.com", "https://www.informatica.com/about-us/careers.html", ("informatica",)),
)

# Verified high-growth / emerging startups from official ATS boards (strictly P3, never P0/MNC)
HIGH_GROWTH_P3_NAMES = frozenset({
    "openai", "anthropic", "notion", "linear", "supabase", "render", "ramp", "perplexity",
    "cohere", "elevenlabs", "coder", "neon", "replit", "posthog", "vanta", "langchain",
    "modal", "resend", "sanity", "baseten", "hex", "incident.io", "vapi", "sierra",
    "airbyte", "prefect", "sentry", "clickhouse", "pinecone", "weaviate", "harvey",
    "zapier", "livekit", "firecrawl", "e2b", "temporal", "runpod", "anyscale", "benchling",
    "crusoe", "workos", "clerk", "inngest", "mintlify", "mercor", "ashby", "mux", "railway",
    "knock", "hightouch", "omni", "motherduck", "fireworks ai", "deepgram", "cartesia",
    "speechmatics", "cognition", "warp", "tldraw", "checkly", "amplitude", "snyk",
    "orca security", "drata", "secureframe", "oyster", "plane", "sarvam ai", "smallest ai",
    "composio", "mastra", "pika", "runway", "braze", "mixpanel", "roblox", "duolingo",
    "gusto", "plaid", "cockroach labs", "grafana labs", "netlify", "pagerduty", "slice",
    "rubrik", "pure storage", "samsara", "toast", "nutanix", "coinbase", "reddit", "coupa",
    "veeva systems", "paytm", "mindtickle", "experian", "continental", "publicis sapient",
})

_KEY_INDEX: dict[str, dict] = {}
_ALIAS_PATTERNS: list[tuple[re.Pattern, dict]] = []

for _item in MNC_MASTER_CATALOG:
    _KEY_INDEX[_item["company_key"]] = _item
    _all_aliases = {_item["company_key"], _item["company_name"].lower(), *(_item["aliases"] or ())}
    for _al in sorted(_all_aliases, key=len, reverse=True):
        if len(_al) < 2:
            continue
        _pat = re.compile(rf"(?<![a-z0-9]){re.escape(_al)}(?![a-z0-9])", re.I)
        _ALIAS_PATTERNS.append((_pat, _item))


def priority_rank(tier: str) -> int:
    return PRIORITY_ORDER.get((tier or "P4").upper(), 1)


def classify_company(company: str, url: str = "") -> dict:
    """Resolve any employer name strictly to P0..P4, category, official portal, and is_mnc flag."""
    raw = fix_mojibake(company or "").strip()
    norm = re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()

    if norm in _KEY_INDEX:
        return dict(_KEY_INDEX[norm])

    for pat, item in _ALIAS_PATTERNS:
        if pat.search(raw):
            return dict(item)

    if norm in HIGH_GROWTH_P3_NAMES or any(h in (url or "").lower() for h in ("jobs.ashbyhq.com", "boards.greenhouse.io", "jobs.lever.co")):
        tier = "P2" if norm in ("paytm",) else "P3"
        return {
            "company_key": norm or "unknown",
            "company_name": raw or "Unknown",
            "category": "I. Major Indian Technology Companies" if tier == "P2" else "Startups & High-Growth Tech",
            "priority_tier": tier,
            "is_mnc": 0,
            "domain": "",
            "career_portal_url": "",
            "aliases": (),
        }

    return {
        "company_key": norm or "unknown",
        "company_name": raw or "Unknown",
        "category": "Verified Employers",
        "priority_tier": "P4",
        "is_mnc": 0,
        "domain": "",
        "career_portal_url": "",
        "aliases": (),
    }


def is_mnc_company(company: str) -> bool:
    """Return True ONLY for genuine P0/P1 Global MNC employers (never small startups)."""
    return bool(classify_company(company).get("is_mnc"))


def sync_mnc_master_table(con, registry_path: Path = Path("companies_registry.json")) -> int:
    """Populate and refresh mnc_companies table from master catalog + registry + integration_health + live jobs."""
    reg_map: dict[str, tuple[str, str]] = {}
    try:
        if registry_path.exists():
            reg = json.loads(registry_path.read_text(encoding="utf-8"))
            for adapter, items in (reg.items() if isinstance(reg, dict) else ()):
                if not isinstance(items, list):
                    continue
                for it in items:
                    cname = fix_mojibake(it.get("company") or "").strip()
                    slug = str(it.get("slug") or it.get("domain") or "").strip()
                    if cname:
                        info = classify_company(cname)
                        reg_map[info["company_key"]] = (adapter, slug)
    except Exception:
        pass
    reg_map.setdefault("google", ("google_careers", "google"))
    reg_map.setdefault("amazon", ("amazon_jobs", "amazon"))
    reg_map.setdefault("atlassian", ("atlassian", "atlassian"))

    health_by_comp: dict[str, tuple[str, int, str]] = {}
    try:
        for hr in con.execute(
            "SELECT company, adapter, status, live_openings, checked_at FROM integration_health"
        ).fetchall():
            info = classify_company(hr["company"] or "")
            health_by_comp[info["company_key"]] = (hr["adapter"], int(hr["live_openings"] or 0), hr["checked_at"] or "")
    except Exception:
        pass

    active_counts: dict[str, tuple[int, int]] = {}
    try:
        cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        for ar in con.execute(
            """SELECT company, COUNT(*) AS cnt,
                      SUM(CASE WHEN published_at IS NOT NULL AND published_at >= ? THEN 1 ELSE 0 END) AS fresh_cnt
               FROM applications
               WHERE status IN ('APPLY_ON_SITE', 'AWAITING_APPROVAL', 'DRAFTED', 'NEEDS_MANUAL_CAPTCHA', 'UNSUPPORTED_FORM', 'SUBMITTED')
               GROUP BY company""",
            (cutoff_24h,),
        ).fetchall():
            info = classify_company(ar["company"] or "")
            prev_c, prev_f = active_counts.get(info["company_key"], (0, 0))
            active_counts[info["company_key"]] = (prev_c + int(ar["cnt"] or 0), prev_f + int(ar["fresh_cnt"] or 0))
    except Exception:
        pass

    upserted = 0
    for item in MNC_MASTER_CATALOG:
        ck = item["company_key"]
        adapter, slug = reg_map.get(ck, ("career_portal", ""))
        h_info = health_by_comp.get(ck)
        if h_info:
            adapter = h_info[0] or adapter
            checked_at = h_info[2]
            istatus = "ACTIVE_API" if h_info[1] > 0 else "CONFIGURED_EMPTY"
        else:
            checked_at = None
            istatus = "PORTAL_MAPPED" if adapter == "career_portal" else "ACTIVE_API"

        act_cnt, fresh_cnt = active_counts.get(ck, (0, 0))
        con.execute(
            """INSERT INTO mnc_companies (
                   company_key, company_name, category, priority_tier, is_mnc,
                   domain, career_portal_url, ats_platform, ats_slug, integration_status,
                   active_openings, new_24h_count, last_checked_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(company_key) DO UPDATE SET
                   company_name = excluded.company_name,
                   category = excluded.category,
                   priority_tier = excluded.priority_tier,
                   is_mnc = excluded.is_mnc,
                   domain = excluded.domain,
                   career_portal_url = excluded.career_portal_url,
                   ats_platform = excluded.ats_platform,
                   ats_slug = excluded.ats_slug,
                   integration_status = excluded.integration_status,
                   active_openings = excluded.active_openings,
                   new_24h_count = excluded.new_24h_count,
                   last_checked_at = COALESCE(excluded.last_checked_at, mnc_companies.last_checked_at),
                   updated_at = CURRENT_TIMESTAMP""",
            (
                ck,
                item["company_name"],
                item["category"],
                item["priority_tier"],
                item["is_mnc"],
                item["domain"],
                item["career_portal_url"],
                adapter,
                slug,
                istatus,
                act_cnt,
                fresh_cnt,
                checked_at,
            ),
        )
        upserted += 1

    con.commit()
    return upserted
