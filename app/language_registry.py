"""Shared NOVA locale registry used by account preferences and Copilot validation."""

SUPPORTED_NOVA_LANGUAGES = frozenset(["ar","en","fr","es","zh","hi","pt","ru","de","ja","ko","it","tr","id","ur","fil","fa","pl","nl","cs","sv","da","no","nb","nn","fi","is","ga","cy","gd","mt","el","sk","hu","ro","bg","hr","sr","bs","sl","mk","sq","uk","be","et","lv","lt","lb","ca","eu","gl","oc","br","rm","fo","ms","th","ta","te","mr","pa","gu","ne","ps","he","az","hy","ka","uz","kk","mn","am","ha","yo","ig","af","zu","xh","ht","ku","co","sc","fur","lld","an","ast","mwl","szl","csb","dsb","hsb","kw","gv","yi","se","sma","smj","smn","sms","krl","vep","cv","tt","ba","os","av","ce","lez","sah","kom","udm","myv","mdf","crh","gag","rom"])
PRIMARY_NOVA_LANGUAGES = frozenset(["ar","en","fr","es","zh","hi","pt","ru","de","ja","ko","it","tr","id","ur","fil","fa","pl","nl","cs","sv"])

PRIMARY_NOVA_LANGUAGE_NAMES = {
    "ar": "Arabic", "en": "English", "fr": "French", "es": "Spanish",
    "zh": "Simplified Chinese", "hi": "Hindi", "pt": "Portuguese",
    "ru": "Russian", "de": "German", "ja": "Japanese", "ko": "Korean",
    "it": "Italian", "tr": "Turkish", "id": "Indonesian", "ur": "Urdu",
    "fil": "Filipino", "fa": "Persian", "pl": "Polish", "nl": "Dutch",
    "cs": "Czech", "sv": "Swedish",
}
