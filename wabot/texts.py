"""Reply templates in English and Hinglish. The bot answers in the register the customer uses."""

from __future__ import annotations

TEXTS: dict[str, dict[str, str]] = {
    "welcome": {
        "en": "Namaste{name}! 🙏 Welcome to *{shop}*.\n{tagline}\n\nYou can type your order (e.g. _1 kg kaju katli and 10 samosa_), "
              "ask anything about delivery or payment, or tap a button below.",
        "hi": "Namaste{name}! 🙏 *{shop}* mein aapka swagat hai.\n{tagline}\n\nAap seedha order likh sakte hain (jaise _1 kg kaju katli aur 10 samosa_), "
              "delivery ya payment ke baare mein kuch bhi poochiye, ya neeche button dabaiye.",
    },
    "welcome_back": {
        "en": "Welcome back{name}! 🙏 Your last order was {last}. Want the same again?",
        "hi": "Wapas aane ke liye shukriya{name}! 🙏 Pichhla order tha {last}. Wahi dobara bhej dein?",
    },
    "menu": {
        "en": "Here is our menu. Pick a category 👇",
        "hi": "Yeh rahi hamari menu list. Category chuniye 👇",
    },
    "category": {
        "en": "{category}: tap an item to see price and add it to your cart.",
        "hi": "{category}: item par tap karke price dekhiye aur cart mein daaliye.",
    },
    "product_card": {
        "en": "*{name}*: {price}\n🧊 {storage}. Stays fresh for about {days}.\n⚠️ Contains: {allergens}\n\nHow much should I add?",
        "hi": "*{name}*: {price}\n🧊 {storage}. Lagbhag {days} tak fresh rehti hai.\n⚠️ Isme hai: {allergens}\n\nKitna add karun?",
    },
    "price_list": {
        "en": "Prices:\n{lines}\n\nType the quantity you want, e.g. _1 kg {first}_.",
        "hi": "Rate:\n{lines}\n\nJitna chahiye likh dijiye, jaise _1 kg {first}_.",
    },
    "added": {
        "en": "✅ Added {added}.\n\n🛒 Cart total: *{subtotal}*{nudge}",
        "hi": "✅ {added} cart mein daal diya.\n\n🛒 Cart total: *{subtotal}*{nudge}",
    },
    "free_delivery_nudge": {
        "en": "\n💡 Add {gap} more for *free delivery*.",
        "hi": "\n💡 {gap} ka aur order karein to *delivery free*.",
    },
    "pair_nudge": {
        "en": "\n🎁 Customers who buy {a} often add *{b}* ({price}).",
        "hi": "\n🎁 {a} ke saath log aksar *{b}* ({price}) bhi lete hain.",
    },
    "cart": {
        "en": "🛒 *Your cart*\n{lines}\n\nSubtotal: {subtotal}\nDelivery: {delivery}\n*Total: {total}*",
        "hi": "🛒 *Aapka cart*\n{lines}\n\nSubtotal: {subtotal}\nDelivery: {delivery}\n*Total: {total}*",
    },
    "cart_empty": {
        "en": "Your cart is empty. Type what you'd like or tap Menu.",
        "hi": "Aapka cart khaali hai. Jo chahiye likhiye ya Menu dabaiye.",
    },
    "cart_cleared": {
        "en": "🗑️ Cart cleared. Start again whenever you like.",
        "hi": "🗑️ Cart khaali kar diya. Jab chahein dobara shuru kijiye.",
    },
    "min_order": {
        "en": "Minimum order for delivery is {min}. Your cart is {subtotal}: add {gap} more to check out.",
        "hi": "Delivery ke liye minimum order {min} hai. Abhi cart {subtotal} ka hai: {gap} ka aur add kijiye.",
    },
    "ask_pincode": {
        "en": "📍 Please send your 6-digit *pincode* so I can check delivery.",
        "hi": "📍 Apna 6-digit *pincode* bhejiye, main delivery check karta hoon.",
    },
    "saved_address": {
        "en": "📍 Deliver to your saved address?\n_{address}_ ({area})",
        "hi": "📍 Pichhle address par hi bhejein?\n_{address}_ ({area})",
    },
    "pincode_ok": {
        "en": "✅ We deliver to *{area}* ({pincode}).\n\nNow please type your full address (house no., street, landmark).",
        "hi": "✅ *{area}* ({pincode}) mein delivery ho jaayegi.\n\nAb apna poora address likhiye (makaan no., gali, landmark).",
    },
    "pincode_bad": {
        "en": "😔 Sorry, we don't deliver to {pincode} yet. You can pick up from our Aminabad shop, or send another pincode.",
        "hi": "😔 Maaf kijiye, {pincode} mein abhi delivery nahi hoti. Aap Aminabad shop se pickup kar sakte hain, ya doosra pincode bhejiye.",
    },
    "pincode_retry": {
        "en": "That doesn't look like a pincode. Please send 6 digits, e.g. 226010.",
        "hi": "Yeh pincode nahi lag raha. 6 digit bhejiye, jaise 226010.",
    },
    "address_retry": {
        "en": "Please type the full address with house number and street (at least 10 characters).",
        "hi": "Poora address likhiye, makaan number aur gali ke saath (kam se kam 10 akshar).",
    },
    "ask_slot": {
        "en": "🕒 When should we deliver?",
        "hi": "🕒 Delivery kab chahiye?",
    },
    "ask_payment": {
        "en": "💳 How would you like to pay? Order total is *{total}*.",
        "hi": "💳 Payment kaise karenge? Order total *{total}* hai.",
    },
    "summary": {
        "en": "🧾 *Please confirm your order*\n{lines}\n\nSubtotal: {subtotal}\nDelivery: {delivery}\n*Total: {total}*\n\n📍 {address}, {area} {pincode}\n🕒 {slot}\n💳 {payment}",
        "hi": "🧾 *Order confirm kijiye*\n{lines}\n\nSubtotal: {subtotal}\nDelivery: {delivery}\n*Total: {total}*\n\n📍 {address}, {area} {pincode}\n🕒 {slot}\n💳 {payment}",
    },
    "confirmed_cod": {
        "en": "🎉 Order *{code}* confirmed! We'll deliver {slot}. Please keep {total} ready (cash or UPI on delivery).\n\nType _track_ anytime to see the status.",
        "hi": "🎉 Order *{code}* confirm ho gaya! Delivery {slot} mein hogi. {total} cash ya UPI se delivery par de dijiye.\n\nStatus dekhne ke liye kabhi bhi _track_ likhiye.",
    },
    "confirmed_upi": {
        "en": "🎉 Order *{code}* placed! Pay *{total}* with any UPI app using this link:\n{link}\n\nor send it to UPI ID *{upi}*. Your order is confirmed as soon as the payment is verified.",
        "hi": "🎉 Order *{code}* ho gaya! Kisi bhi UPI app se *{total}* is link par pay kijiye:\n{link}\n\nya UPI ID *{upi}* par bhejiye. Payment verify hote hi order confirm ho jaayega.",
    },
    "order_status": {
        "en": "📦 Order *{code}* ({items}): *{status}*.\nDelivery slot: {slot}. Total {total}.",
        "hi": "📦 Order *{code}* ({items}): *{status}*.\nDelivery slot: {slot}. Total {total}.",
    },
    "no_orders": {
        "en": "I couldn't find any order on this number. Want to place one?",
        "hi": "Is number par koi order nahi mila. Naya order karein?",
    },
    "order_not_found": {
        "en": "I couldn't find order {code} on this number. Please check the order number.",
        "hi": "Is number par order {code} nahi mila. Order number check kar lijiye.",
    },
    "cancel_confirm": {
        "en": "Cancel order *{code}* ({total})?",
        "hi": "Order *{code}* ({total}) cancel kar dein?",
    },
    "cancelled": {
        "en": "❌ Order {code} cancelled.{refund}",
        "hi": "❌ Order {code} cancel ho gaya.{refund}",
    },
    "cancel_refund": {
        "en": " Any UPI payment will be refunded in 3 to 5 working days.",
        "hi": " UPI payment hua tha to 3 se 5 working din mein refund aa jaayega.",
    },
    "cannot_cancel": {
        "en": "Order {code} is already *{status}*, so it can't be cancelled here. I've asked our team to help you.",
        "hi": "Order {code} pehle hi *{status}* hai, isliye yahan se cancel nahi ho sakta. Maine team ko bata diya hai.",
    },
    "kept": {
        "en": "👍 No problem, your order stays as it is.",
        "hi": "👍 Theek hai, order waise hi rahega.",
    },
    "handoff": {
        "en": "🙋 I've passed this to our team. A person will reply here shortly (shop hours {hours}). Type _menu_ to come back to me.",
        "hi": "🙋 Maine aapki baat team tak pahuncha di hai. Thodi der mein koi yahin reply karega (shop time {hours}). Mujhse baat karne ke liye _menu_ likhiye.",
    },
    "handoff_waiting": {
        "en": "Our team has your message and will reply soon. Type _menu_ to talk to the bot again.",
        "hi": "Team ko aapka message mil gaya hai, jaldi reply aayega. Bot se baat karne ke liye _menu_ likhiye.",
    },
    "bulk": {
        "en": "🎊 Great, we love bulk orders! Our sales team will call you back today with special pricing.\n\nTo help them, please share: occasion, items, quantity, date and delivery city.",
        "hi": "🎊 Bahut badhiya! Bulk order par special rate milta hai, hamari sales team aaj hi call karegi.\n\nBas itna bata dijiye: mauka (shaadi/office), items, quantity, date aur city.",
    },
    "complaint": {
        "en": "😔 I'm really sorry about this. I've flagged it to our manager as a priority. If you can, send a photo of the item here. We will replace it or refund you.",
        "hi": "😔 Iske liye maafi chahte hain. Maine manager ko priority par bata diya hai. Ho sake to item ki photo yahin bhejiye. Hum replace ya refund kar denge.",
    },
    "thanks": {
        "en": "Happy to help! 🙏",
        "hi": "Aapka shukriya! 🙏",
    },
    "thanks_cart": {
        "en": "Happy to help! 🙏 You still have {n} item(s) in your cart ({subtotal}). Want to check out?",
        "hi": "Shukriya! 🙏 Aapke cart mein abhi {n} item ({subtotal}) hain. Order pura karein?",
    },
    "fallback": {
        "en": "Sorry, I didn't get that 🙈. You can type an order like _1 kg kaju katli_, ask about delivery or payment, or talk to our team.",
        "hi": "Maaf kijiye, samajh nahi aaya 🙈. Aap order likh sakte hain jaise _1 kg kaju katli_, delivery/payment ke baare mein pooch sakte hain, ya team se baat kar sakte hain.",
    },
    "unknown_answer": {
        "en": "I don't have that information yet. Shall I ask our team to answer?",
        "hi": "Iski jaankari mere paas abhi nahi hai. Team se jawab dilwa doon?",
    },
    "deliver_yes": {
        "en": "✅ Yes, we deliver to *{area}* ({pincode}). Delivery is {fee}, free above {free}.",
        "hi": "✅ Haan, *{area}* ({pincode}) mein delivery hoti hai. Delivery charge {fee}, {free} se upar free.",
    },
    "product_info": {
        "en": "*{name}* ({price}): {storage}, stays fresh for about {days}. Contains: {allergens}.",
        "hi": "*{name}* ({price}): {storage}, lagbhag {days} tak fresh. Isme hai: {allergens}.",
    },
    "reprompt": {
        "en": "\n\n(Back to your order 👇)",
        "hi": "\n\n(Ab order par wapas 👇)",
    },
    "cart_reminder": {
        "en": "Hi{name}! 👋 You left {items} in your cart ({subtotal}). Shall we deliver today?",
        "hi": "Hi{name}! 👋 Aapke cart mein {items} ({subtotal}) reh gaya hai. Aaj hi bhijwa dein?",
    },
    "status_update": {
        "en": "📦 Update on order *{code}*: {status}.",
        "hi": "📦 Order *{code}* update: {status}.",
    },
}

BUTTONS: dict[str, dict[str, str]] = {
    "menu": {"en": "🛍️ Menu", "hi": "🛍️ Menu"},
    "track": {"en": "📦 Track order", "hi": "📦 Order status"},
    "human": {"en": "🙋 Talk to team", "hi": "🙋 Team se baat"},
    "checkout": {"en": "✅ Checkout", "hi": "✅ Order karein"},
    "add_more": {"en": "➕ Add more", "hi": "➕ Aur add"},
    "cart": {"en": "🛒 View cart", "hi": "🛒 Cart dekhein"},
    "clear": {"en": "🗑️ Clear cart", "hi": "🗑️ Cart khaali"},
    "repeat": {"en": "🔁 Repeat order", "hi": "🔁 Wahi order"},
    "saved": {"en": "✅ Yes, same", "hi": "✅ Haan, wahi"},
    "new_addr": {"en": "📍 New address", "hi": "📍 Naya address"},
    "cod": {"en": "💵 Cash on delivery", "hi": "💵 Cash on delivery"},
    "upi": {"en": "📲 UPI / GPay", "hi": "📲 UPI / GPay"},
    "confirm": {"en": "✅ Confirm order", "hi": "✅ Confirm"},
    "edit": {"en": "✏️ Change cart", "hi": "✏️ Cart badlein"},
    "yes_cancel": {"en": "Yes, cancel", "hi": "Haan, cancel"},
    "no_keep": {"en": "No, keep it", "hi": "Nahi, rehne do"},
    "slots": {"en": "Choose slot", "hi": "Slot chuniye"},
    "categories": {"en": "See menu", "hi": "Menu dekhein"},
    "items": {"en": "See items", "hi": "Items dekhein"},
}

STATUS_LABELS = {
    "awaiting_payment": {"en": "waiting for UPI payment", "hi": "UPI payment ka intezaar"},
    "confirmed": {"en": "confirmed, will be prepared fresh", "hi": "confirm, taaza banaya jaayega"},
    "preparing": {"en": "being packed", "hi": "pack ho raha hai"},
    "out_for_delivery": {"en": "out for delivery 🛵", "hi": "delivery ke liye nikal gaya 🛵"},
    "delivered": {"en": "delivered ✅", "hi": "deliver ho gaya ✅"},
    "cancelled": {"en": "cancelled", "hi": "cancel"},
}

STORAGE = {
    "fridge": {"en": "Keep in the fridge", "hi": "Fridge mein rakhiye"},
    "room": {"en": "Store in an airtight box at room temperature", "hi": "Room temperature par airtight dabbe mein rakhiye"},
}


def t(key: str, lang: str, **kw) -> str:
    entry = TEXTS[key]
    return entry.get(lang, entry["en"]).format(**kw)


def b(key: str, lang: str) -> str:
    entry = BUTTONS[key]
    return entry.get(lang, entry["en"])
