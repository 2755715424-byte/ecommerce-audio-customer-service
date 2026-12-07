"""结算集成测试：业务写入放在外层事务中，测试结束全部回滚。"""
import os
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from audio_business import database
from audio_business.errors import AppError
from audio_business.routers import trade
from ecommerce_service import checkout
from ecommerce_service.listening import create_app
from ecommerce_service.common.auth import Principal, create_access_token


def test_checkout_requires_user_token():
    client = TestClient(create_app())
    for method, url, body in [
        ('GET', '/api/v1/audio/checkout/options', None),
        ('POST', '/api/v1/audio/checkout/quote', {'itemType': 'album', 'itemId': 1}),
        ('POST', '/api/v1/audio/orders/ORD_unknown/pay', {'paymentChannel': 'balance'}),
    ]:
        assert client.request(method, url, json=body).status_code == 401


@pytest.fixture
def db():
    if os.getenv('AUDIO_CHECKOUT_DB_TESTS') != '1':
        pytest.skip('set AUDIO_CHECKOUT_DB_TESTS=1 for rollback-only PostgreSQL tests')
    with database.pool.connection() as conn:
        token = database._transaction.set(conn)
        try:
            yield conn
        finally:
            conn.rollback()
            database._transaction.reset(token)


@pytest.fixture
def product(db):
    row = database.fetch_one("""SELECT a.id FROM audio_album a JOIN album_price_rule r ON r.album_id=a.id
        WHERE a.album_status='published' AND r.yn=1 AND r.price_type='album_paid' AND r.album_price_amount>0
        AND r.effective_from<=now() AND (r.effective_to IS NULL OR r.effective_to>now())
        AND NOT EXISTS(SELECT 1 FROM entitlement_record e WHERE e.user_id=1 AND e.target_type='album'
            AND e.target_id=a.id AND e.entitlement_status='active' AND e.valid_from<=now()
            AND (e.valid_to IS NULL OR e.valid_to>=now())) ORDER BY a.id LIMIT 1""")
    assert row, '需要一个用户 1 尚未购买的在售专辑'
    return checkout.CheckoutItem(itemType='album', itemId=row['id'])


def create(product, key=None):
    quote = checkout.quote_checkout(product, 1)['data']
    body = checkout.CheckoutOrder(**product.model_dump(), expectedAmount=quote['amount'], currencyCode=quote['currencyCode'])
    return checkout.create_checkout_order(body, 1, key or uuid4().hex)['data']


def test_price_tampering_is_rejected(product):
    before = database.fetch_one('SELECT count(*) n FROM content_order')['n']
    body = checkout.CheckoutOrder(**product.model_dump(), expectedAmount=0, currencyCode='CNY')
    with pytest.raises(AppError) as error:
        checkout.create_checkout_order(body, 1, uuid4().hex)
    assert error.value.code == 'PRICE_CHANGED'
    assert database.fetch_one('SELECT count(*) n FROM content_order')['n'] == before


def test_order_retry_and_second_click_reuse_order(product):
    key = uuid4().hex
    first = create(product, key)
    assert create(product, key)['order']['orderId'] == first['order']['orderId']
    second = create(product)
    assert second['reused'] and second['order']['orderId'] == first['order']['orderId']


def test_idempotency_key_cannot_change_payload(product):
    key = uuid4().hex
    create(product, key)
    body = checkout.CheckoutOrder(**product.model_dump(), expectedAmount=0, currencyCode='CNY')
    with pytest.raises(AppError) as error:
        checkout.create_checkout_order(body, 1, key)
    assert error.value.code == 'IDEMPOTENCY_CONFLICT'


def test_demo_requires_explicit_confirmation(product):
    number = create(product)['order']['orderNo']
    with pytest.raises(AppError) as error:
        checkout.pay_checkout_order(number, checkout.CheckoutPayment(paymentChannel='wechat_pay'), 1)
    assert error.value.code == 'DEMO_CONFIRMATION_REQUIRED'


def test_pay_enforces_ownership(product):
    number = create(product)['order']['orderNo']
    with pytest.raises(AppError) as error:
        checkout.pay_checkout_order(number, checkout.CheckoutPayment(paymentChannel='balance'), 2)
    assert error.value.code == 'ORDER_NOT_FOUND'


def test_demo_payment_grants_right_once_and_retries_are_safe(product, monkeypatch):
    monkeypatch.setattr(checkout, 'ENABLE_DEMO_CHECKOUT', True)
    created = create(product)['order']
    body = checkout.CheckoutPayment(paymentChannel='alipay', demoConfirmed=True)
    paid = checkout.pay_checkout_order(created['orderNo'], body, 1)['data']
    again = checkout.pay_checkout_order(created['orderNo'], body, 1)['data']
    assert paid['order']['orderStatus'] == 'paid' and again['alreadyPaid']
    payments = database.fetch_all("SELECT * FROM payment_record WHERE pay_subject_type='content_order' AND pay_subject_id=%s AND payment_status='success'", (created['orderId'],))
    assert len(payments) == 1 and payments[0]['payment_channel'] == 'alipay'
    assert database.fetch_one("SELECT count(*) n FROM entitlement_record WHERE order_id=%s AND entitlement_status='active'", (created['orderId'],))['n'] == 1
    with pytest.raises(AppError) as error:
        checkout.quote_checkout(product, 1)
    assert error.value.code == 'ORDER_ITEM_ALREADY_OWNED'


def test_disabled_demo_cannot_settle(product, monkeypatch):
    monkeypatch.setattr(checkout, 'ENABLE_DEMO_CHECKOUT', False)
    number = create(product)['order']['orderNo']
    with pytest.raises(AppError):
        checkout.pay_checkout_order(number, checkout.CheckoutPayment(paymentChannel='wechat_pay', demoConfirmed=True), 1)
    assert database.fetch_one('SELECT order_status FROM content_order WHERE order_no=%s', (number,))['order_status'] != 'paid'


def test_wallet_insufficient_keeps_order_unpaid(product):
    number = create(product)['order']['orderNo']
    database.execute('UPDATE wallet_account SET available_amount=0,balance_amount=frozen_amount WHERE user_id=1')
    with pytest.raises(AppError) as error:
        checkout.pay_checkout_order(number, checkout.CheckoutPayment(paymentChannel='balance'), 1)
    assert error.value.code == 'WALLET_BALANCE_NOT_ENOUGH'
    assert database.fetch_one('SELECT order_status FROM content_order WHERE order_no=%s', (number,))['order_status'] != 'paid'


def test_wallet_payment_debits_once(product):
    created = create(product)['order']
    database.execute("UPDATE wallet_account SET available_amount=10000,balance_amount=10000+frozen_amount,wallet_status='active' WHERE user_id=1 AND currency_code='CNY'")
    body = checkout.CheckoutPayment(paymentChannel='balance')
    checkout.pay_checkout_order(created['orderNo'], body, 1)
    checkout.pay_checkout_order(created['orderNo'], body, 1)
    wallet = database.fetch_one("SELECT available_amount FROM wallet_account WHERE user_id=1 AND currency_code='CNY'")
    assert wallet['available_amount'] == Decimal('10000') - Decimal(str(created['payableAmount']))
    assert database.fetch_one("SELECT count(*) n FROM wallet_ledger WHERE related_type='content_order' AND related_id=%s", (created['orderId'],))['n'] == 1


def test_cancelled_order_cannot_pay(product):
    created = create(product)['order']
    database.execute("UPDATE content_order SET order_status='cancelled' WHERE id=%s", (created['orderId'],))
    with pytest.raises(AppError) as error:
        checkout.pay_checkout_order(created['orderNo'], checkout.CheckoutPayment(paymentChannel='balance'), 1)
    assert error.value.code == 'PAY_SUBJECT_NOT_PAYABLE'


def test_vip_renewal_extends_existing_expiry(db, monkeypatch):
    monkeypatch.setattr(checkout, 'ENABLE_DEMO_CHECKOUT', True)
    plan = database.fetch_one("SELECT * FROM vip_plan WHERE yn=1 AND member_level='vip' ORDER BY id LIMIT 1")
    assert plan
    old_expiry = trade.local_now() + timedelta(days=10)
    database.execute("UPDATE member_account SET member_level='vip',member_status='active',valid_from=now(),valid_to=%s WHERE user_id=1", (old_expiry,))
    product = checkout.CheckoutItem(itemType='vip_plan', itemId=plan['id'])
    created = create(product)['order']
    checkout.pay_checkout_order(created['orderNo'], checkout.CheckoutPayment(paymentChannel='wechat_pay', demoConfirmed=True), 1)
    member = database.fetch_one('SELECT valid_to FROM member_account WHERE user_id=1')
    assert member['valid_to'] == old_expiry + timedelta(days=plan['duration_days'])


def test_callback_rechecks_balance_after_payment_creation(product):
    created = create(product)['order']
    database.execute("UPDATE wallet_account SET available_amount=10000,balance_amount=10000+frozen_amount,wallet_status='active' WHERE user_id=1 AND currency_code='CNY'")
    payment = trade.create_payment(trade.PaymentCreateRequest(paySubjectType='content_order', paySubjectId=created['orderId'], paymentChannel='balance'), 1)['data']['payment']
    database.execute('UPDATE wallet_account SET available_amount=0,balance_amount=frozen_amount WHERE user_id=1')
    # 用 savepoint 验证整个付款事务回滚，不会留下错误的成功状态。
    conn = database._transaction.get()
    with pytest.raises(AppError), conn.transaction():
        trade.handle_payment_notification(trade.PaymentNotificationRequest(paymentNo=payment['paymentNo'], paymentStatus='success'), trade.DEMO_PAYMENT_SIGNATURE)
    assert database.fetch_one('SELECT payment_status FROM payment_record WHERE payment_no=%s', (payment['paymentNo'],))['payment_status'] == 'created'


def test_http_checkout_contract_and_order_detail(product, monkeypatch):
    monkeypatch.setattr(checkout, 'ENABLE_DEMO_CHECKOUT', True)
    client = TestClient(create_app())
    token = create_access_token(Principal(user_id='audio_user_001', role='user'))
    headers = {'Authorization': 'Bearer ' + token, 'Idempotency-Key': uuid4().hex}
    quoted = client.post('/api/v1/audio/checkout/quote', json=product.model_dump(), headers=headers)
    assert quoted.status_code == 200, quoted.text
    quote = quoted.json()['data']
    response = client.post('/api/v1/audio/checkout/orders', json={**product.model_dump(), 'expectedAmount': quote['amount'], 'currencyCode': quote['currencyCode']}, headers=headers)
    assert response.status_code == 200, response.text
    created = response.json()['data']['order']
    # 从主测试事务能看到 HTTP 创建的订单，证实接口没有逃逸回滚范围。
    assert database.fetch_one('SELECT id FROM content_order WHERE id=%s', (created['orderId'],))
    paid = client.post('/api/v1/audio/orders/' + created['orderNo'] + '/pay', json={'paymentChannel': 'alipay', 'demoConfirmed': True}, headers=headers)
    assert paid.status_code == 200, paid.text
    assert paid.json()['data']['order']['orderStatus'] == 'paid'
    detail = client.get('/api/v1/audio/orders/' + created['orderNo'], headers=headers)
    assert detail.status_code == 200
    data = detail.json()['data']
    assert data['status'] == 'paid' and data['details']['payments'] and data['details']['entitlements']
