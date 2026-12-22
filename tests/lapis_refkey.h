// SPDX-License-Identifier: BSD-2-Clause-Patent
// UniXNU/AppleKeyStoreState test_closed_boundary.py, adapted to the lapis device bag.
#include <algorithm>
// Host DER test builders for selector 43 requests.
static std::vector<uint8_t> derTlv(uint8_t tag, const uint8_t *data, size_t len) {
    std::vector<uint8_t> out;
    out.push_back(tag);
    if (len < 0x80) {
        out.push_back((uint8_t)len);
    } else if (len < 0x100) {
        out.push_back(0x81);
        out.push_back((uint8_t)len);
    } else {
        out.push_back(0x82);
        out.push_back((uint8_t)(len >> 8));
        out.push_back((uint8_t)(len & 0xff));
    }
    out.insert(out.end(), data, data + len);
    return out;
}
static std::vector<uint8_t> derUtf8(const std::string &s) {
    return derTlv(0x0c, reinterpret_cast<const uint8_t *>(s.data()), s.size());
}
static std::vector<uint8_t> derOctet(const std::vector<uint8_t> &v) {
    return derTlv(0x04, v.data(), v.size());
}
static std::vector<uint8_t> derBool(uint8_t rawVal) {
    return derTlv(0x01, &rawVal, 1);
}
static std::vector<uint8_t> derInt(int64_t v) {
    uint8_t raw[16];
    unixnu::aks_refkey::DerBuf b{raw, sizeof raw};
    unixnu::aks_refkey::writeInt(b, v);
    assert(b.ok);
    return std::vector<uint8_t>(raw, raw + b.len);
}
static std::vector<uint8_t> derDict(std::vector<std::pair<std::string, std::vector<uint8_t>>> kvs) {
    std::vector<std::vector<uint8_t>> elems;
    for (const auto &kv : kvs) {
        std::vector<uint8_t> pair = derUtf8(kv.first);
        pair.insert(pair.end(), kv.second.begin(), kv.second.end());
        elems.push_back(derTlv(0x30, pair.data(), pair.size()));
    }
    std::sort(elems.begin(), elems.end());
    std::vector<uint8_t> body;
    for (const auto &e : elems) body.insert(body.end(), e.begin(), e.end());
    return derTlv(0x31, body.data(), body.size());
}

static IOReturn callRefKey(IOUserClient *client, const std::vector<uint8_t> &req,
                           std::vector<uint8_t> &respOut, bool useDescriptor = false,
                           int32_t bag = -3) {
    uint64_t bagIn[1] = {static_cast<uint64_t>(bag)};
    if (useDescriptor) {
        IOMemoryDescriptor desc;
        IOExternalMethodArguments a{bagIn, 1, nullptr, 0, nullptr, 0, &desc, 0, req.data(), (uint32_t)req.size()};
        IOReturn rc = client->externalMethod(43, &a);
        if (rc == kIOReturnSuccess) respOut.assign(desc.bytes, desc.bytes + a.structureOutputDescriptorSize);
        else respOut.clear();
        return rc;
    }
    uint8_t outBuf[4096];
    IOExternalMethodArguments a{bagIn, 1, nullptr, 0, outBuf, sizeof outBuf, nullptr, 0, req.data(), (uint32_t)req.size()};
    IOReturn rc = client->externalMethod(43, &a);
    if (rc == kIOReturnSuccess) respOut.assign(outBuf, outBuf + a.structureOutputSize);
    else respOut.clear();
    return rc;
}

static std::vector<uint8_t> testUserRefKey(IOUserClient *owner, IOUserClient *other) {
    std::vector<uint8_t> blob, cipher, result;
    auto create = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}});
    assert(callRefKey(owner, create, blob, false, -501) == kIOReturnSuccess);
    auto encrypt = derDict({{"o", derUtf8("oe")}, {"rk", blob}, {"d", derOctet({1, 2, 3})}});
    assert(callRefKey(owner, encrypt, cipher, true, -2) == kIOReturnSuccess);
    auto decrypt = derDict({{"o", derUtf8("od")}, {"rk", blob}, {"d", cipher}});
    assert(callRefKey(owner, decrypt, result, false, -501) == kIOReturnSuccess);
    assert(result == derOctet({1, 2, 3}));
    assert(callRefKey(other, decrypt, result, false, -501) != kIOReturnSuccess);
    assert(callRefKey(other, decrypt, result, false, -502) == unixnu::aks_refkey::kReturnDecodeError);
    assert(callRefKey(owner, decrypt, result) == unixnu::aks_refkey::kReturnDecodeError);
    return decrypt;
}

static void testTokenClient(IOUserClient *token, IOUserClient *stateOnly) {
    auto create = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}});
    std::vector<uint8_t> blob;
    assert(callRefKey(stateOnly, create, blob) == kIOReturnNotPermitted);
    assert(callRefKey(token, create, blob) == kIOReturnSuccess && !blob.empty());

    IOMemoryDescriptor input, output;
    assert(create.size() <= sizeof(input.bytes));
    memcpy(input.bytes, create.data(), create.size());
    input.length = create.size();
    uint64_t device = 0xfffffffdU;
    IOExternalMethodArguments args{&device, 1, nullptr, 0, nullptr, 0, &output, 0,
                                   nullptr, 0, &input, (uint32_t)input.length};
    assert(token->externalMethod(43, &args) == kIOReturnSuccess);
    assert(args.structureOutputDescriptorSize == blob.size());
    assert(input.prepared == 1 && input.completed == 1);
    assert(output.prepared == 1 && output.completed == 1);
    output.length = 1;
    assert(token->externalMethod(43, &args) == kIOReturnNoSpace);
    gLog.clear();
    auto asymmetric = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(1)}});
    for (unsigned i = 0; i < 2; ++i)
        assert(callRefKey(token, asymmetric, blob) == kIOReturnUnsupported);
    assert(gLog.size() == 1 && gLog[0] == "AppleKeyStore: selector 43 refused: non-symmetric key creation\n");
    assert(callRefKey(token, derDict({{"o", derUtf8("osign")}}), blob) == kIOReturnUnsupported);
    assert(callRefKey(token, {0x31, 0x01}, blob) == kIOReturnBadArgument);
    assert(gLog.size() == 3 && gLog[1].find("unsupported operation") != std::string::npos);
    assert(gLog[2].find("invalid request") != std::string::npos);
}

static void testSelector43(IOUserClient *client) {
    using namespace unixnu::aks_refkey;

    std::vector<uint8_t> resp;
    auto ocReq = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}});
    uint64_t userBag = static_cast<uint64_t>(-501);
    IOExternalMethodArguments user{&userBag, 1, nullptr, 0, nullptr, 0, nullptr, 0,
                                   ocReq.data(), (uint32_t)ocReq.size()};
    assert(client->externalMethod(43, &user) == kIOReturnUnsupported);

    // Create symmetric ref-key ("oc"), verify canonical sorted DER SET and 'UXRK' magic + MAC.
    std::vector<uint8_t> rkBlob1, rkBlob2;
    assert(callRefKey(client, ocReq, rkBlob1, true) == kIOReturnSuccess);
    assert(callRefKey(client, ocReq, rkBlob2, false) == kIOReturnSuccess);
    assert(rkBlob1 != rkBlob2); // unique random key_id per create

    // Verify canonical DER SET sorting of outer and inner "rk" dicts.
    DerView innerRk;
    assert(dictFind({rkBlob1.data(), rkBlob1.size()}, "rk", innerRk));
    DerView idDer, idVal;
    assert(dictFind(innerRk, "id", idDer) && readExactTlv(idDer, kTagOctet, idVal));
    assert(idVal.len == kRefKeyIdFieldSize && loadLe32(idVal.data) == kRefKeyMagic);

    // Encrypt ("oe") & Decrypt ("od") round-trip + plaintext confidentiality + tamper rejection.
    const std::string secretStr = "UniXNU-Super-Secret-Keychain-Payload-42!";
    std::vector<uint8_t> secret(secretStr.begin(), secretStr.end());
    auto oeReq = derDict({{"o", derUtf8("oe")}, {"rk", rkBlob1}, {"d", derOctet(secret)}});
    std::vector<uint8_t> cipherDer;
    assert(callRefKey(client, oeReq, cipherDer) == kIOReturnSuccess);

    // Verify ciphertext envelope has 'UXRC' magic and does NOT contain plaintext bytes.
    DerView env;
    assert(readExactTlv({cipherDer.data(), cipherDer.size()}, kTagOctet, env));
    assert(env.len == kCipherHeaderSize + secret.size());
    assert(loadLe32(env.data) == kRefCipherMagic);
    auto foundPlain = std::search(cipherDer.begin(), cipherDer.end(), secret.begin(), secret.end());
    assert(foundPlain == cipherDer.end());

    // Decrypt ("od") round-trip succeeds and recovers exact plaintext.
    auto odReq = derDict({{"o", derUtf8("od")}, {"rk", rkBlob1}, {"d", cipherDer}});
    std::vector<uint8_t> plainDer;
    assert(callRefKey(client, odReq, plainDer) == kIOReturnSuccess);
    DerView recovered;
    assert(readExactTlv({plainDer.data(), plainDer.size()}, kTagOctet, recovered));
    assert(recovered.len == secret.size() && memcmp(recovered.data, secret.data(), secret.size()) == 0);

    // Wrong ref-key ("rkBlob2") cannot unseal rkBlob1's ciphertext.
    auto wrongKeyOd = derDict({{"o", derUtf8("od")}, {"rk", rkBlob2}, {"d", cipherDer}});
    assert(callRefKey(client, wrongKeyOd, plainDer) == kReturnDecodeError);

    // Tampering with any byte in 'UXRC' (magic, class, key_id, tag, or ciphertext) is rejected.
    for (size_t offset : {size_t(0), size_t(4), size_t(12), size_t(24), size_t(31), env.len - 1}) {
        std::vector<uint8_t> badEnv(env.data, env.data + env.len);
        badEnv[offset] ^= 0x01;
        auto badOd = derDict({{"o", derUtf8("od")}, {"rk", rkBlob1}, {"d", derOctet(badEnv)}});
        assert(callRefKey(client, badOd, plainDer) == kReturnDecodeError);
    }

    // Tampering with 'UXRK' blob (MAC or key_id) is rejected.
    {
        std::vector<uint8_t> badBlob = rkBlob1;
        // Flip last byte of id field (inside inner rk).
        auto pos = std::search(badBlob.begin(), badBlob.end(), idVal.data, idVal.data + idVal.len);
        assert(pos != badBlob.end());
        *(pos + kRefKeyIdFieldSize - 1) ^= 0x80;
        auto badBlobOd = derDict({{"o", derUtf8("od")}, {"rk", badBlob}, {"d", cipherDer}});
        assert(callRefKey(client, badBlobOd, plainDer) == kReturnDecodeError);
    }

    // Wrap ("ow") & Unwrap ("ouw") round-trip.
    auto owReq = derDict({{"o", derUtf8("ow")}, {"rk", rkBlob1}, {"d", derOctet(secret)}});
    std::vector<uint8_t> wrappedDer;
    assert(callRefKey(client, owReq, wrappedDer) == kIOReturnSuccess);
    auto ouwReq = derDict({{"o", derUtf8("ouw")}, {"rk", rkBlob1}, {"d", wrappedDer}});
    assert(callRefKey(client, ouwReq, plainDer) == kIOReturnSuccess);
    assert(readExactTlv({plainDer.data(), plainDer.size()}, kTagOctet, recovered));
    assert(recovered.len == secret.size() && memcmp(recovered.data, secret.data(), secret.size()) == 0);

    // Create-and-encrypt ("ocwe") & Create-and-wrap ("ocww"): SEQUENCE { OCTET(cipher_der), OCTET(blob_der) }.
    for (const char *op : {"ocwe", "ocww"}) {
        auto req = derDict({{"o", derUtf8(op)}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"d", derOctet(secret)}});
        std::vector<uint8_t> seqOut;
        assert(callRefKey(client, req, seqOut, true) == kIOReturnSuccess);
        DerView seqBody;
        assert(readExactTlv({seqOut.data(), seqOut.size()}, kTagSeq, seqBody));
        uint8_t t0 = 0, t1 = 0;
        DerView cOct, bOct;
        size_t l0 = 0, l1 = 0;
        assert(readTlv(seqBody, t0, cOct, l0) && t0 == kTagOctet);
        assert(readTlv({seqBody.data + l0, seqBody.len - l0}, t1, bOct, l1) && t1 == kTagOctet);
        assert(l0 + l1 == seqBody.len);
        std::vector<uint8_t> cVec(cOct.data, cOct.data + cOct.len);
        std::vector<uint8_t> bVec(bOct.data, bOct.data + bOct.len);
        auto decReq = derDict({{"o", derUtf8(std::string(op) == "ocwe" ? "od" : "ouw")}, {"rk", bVec}, {"d", cVec}});
        assert(callRefKey(client, decReq, plainDer) == kIOReturnSuccess);
        assert(readExactTlv({plainDer.data(), plainDer.size()}, kTagOctet, recovered));
        assert(recovered.len == secret.size() && memcmp(recovered.data, secret.data(), secret.size()) == 0);
    }

    // Delete ("odel").
    auto delReq = derDict({{"o", derUtf8("odel")}, {"rk", rkBlob1}});
    assert(callRefKey(client, delReq, resp) == kIOReturnSuccess && resp.empty());

    // Key-class validation: kKeyClassAkpu (12, and with generation bits) -> kIOReturnNotFound (0xe00002f0).
    for (int64_t badClass : {int64_t(12), int64_t(0x8000000c)}) {
        auto akpuReq = derDict({{"o", derUtf8("oc")}, {"bc", derInt(badClass)}, {"kt", derInt(0)}});
        assert(callRefKey(client, akpuReq, resp) == kReturnNotFound);
    }

    // Asymmetric key rejection: kt != 0 -> kIOReturnUnsupported (0xe00002c7).
    for (int64_t asymKt : {int64_t(1), int64_t(3), int64_t(4)}) {
        auto asymOc = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(asymKt)}});
        assert(callRefKey(client, asymOc, resp) == kReturnUnsupported);
        auto asymOcwe = derDict({{"o", derUtf8("ocwe")}, {"bc", derInt(10)}, {"kt", derInt(asymKt)}, {"d", derOctet(secret)}});
        assert(callRefKey(client, asymOcwe, resp) == kReturnUnsupported);
    }

    // ACL enforcement:
    //  a) "prp": true -> 0xe007c008
    auto prpTrueEd = derOctet(derDict({{"acl", derDict({{"prp", derBool(0x01)}, {"dacl", derBool(0x01)}})}}));
    auto prpReq = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"ed", prpTrueEd}});
    assert(callRefKey(client, prpReq, resp) == kReturnPolicyError);

    //  b) Biometry/passcode constraint (unsupported ACL op or dict constraint) -> 0xe007c008
    auto bioAclEd = derOctet(derDict({{"acl", derDict({{"od", derDict({{"cbio", derInt(1)}})}})}}));
    auto bioReq = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"ed", bioAclEd}});
    assert(callRefKey(client, bioReq, resp) == kReturnPolicyError);

    //  c) Metadata-only ACL ("prp": false, no op grants) -> 0xe007c008
    auto metaOnlyEd = derOctet(derDict({{"acl", derDict({{"prp", derBool(0x00)}})}}));
    auto metaReq = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"ed", metaOnlyEd}});
    assert(callRefKey(client, metaReq, resp) == kReturnPolicyError);

    //  d) Malformed "prp" (non-boolean) -> 0xe007c009
    auto badPrpEd = derOctet(derDict({{"acl", derDict({{"prp", derInt(1)}})}}));
    auto badPrpReq = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"ed", badPrpEd}});
    assert(callRefKey(client, badPrpReq, resp) == kReturnPolicyInvalid);

    //  e) Per-op ACL ("oe": true only -> allows "oe", refuses "od" and "odel" with 0xe007c008)
    auto oeOnlyEd = derOctet(derDict({{"acl", derDict({{"oe", derBool(0x01)}})}}));
    auto oeOnlyCreate = derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"ed", oeOnlyEd}});
    std::vector<uint8_t> oeOnlyRk;
    assert(callRefKey(client, oeOnlyCreate, oeOnlyRk) == kIOReturnSuccess);
    assert(callRefKey(client, derDict({{"o", derUtf8("oe")}, {"rk", oeOnlyRk}, {"d", derOctet(secret)}}), cipherDer) == kIOReturnSuccess);
    assert(callRefKey(client, derDict({{"o", derUtf8("od")}, {"rk", oeOnlyRk}, {"d", cipherDer}}), plainDer) == kReturnPolicyError);
    assert(callRefKey(client, derDict({{"o", derUtf8("odel")}, {"rk", oeOnlyRk}}), resp) == kReturnPolicyError);

    //  f) "dacl": true allows all ops ("oe", "od", "odel")
    auto daclEd = derOctet(derDict({{"acl", derDict({{"dacl", derBool(0xff)}})}}));
    std::vector<uint8_t> daclRk;
    assert(callRefKey(client, derDict({{"o", derUtf8("oc")}, {"bc", derInt(10)}, {"kt", derInt(0)}, {"ed", daclEd}}), daclRk) == kIOReturnSuccess);
    assert(callRefKey(client, derDict({{"o", derUtf8("oe")}, {"rk", daclRk}, {"d", derOctet(secret)}}), cipherDer) == kIOReturnSuccess);
    assert(callRefKey(client, derDict({{"o", derUtf8("od")}, {"rk", daclRk}, {"d", cipherDer}}), plainDer) == kIOReturnSuccess);
    assert(callRefKey(client, derDict({{"o", derUtf8("odel")}, {"rk", daclRk}}), resp) == kIOReturnSuccess);

    //  g) Unknown op -> kIOReturnUnsupported
    assert(callRefKey(client, derDict({{"o", derUtf8("osign")}}), resp) == kReturnUnsupported);
}
