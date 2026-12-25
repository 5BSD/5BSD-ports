"""Steps of guest-neutron.sh."""
import os
import time

import osguest as og

CONF = og.PREFIX + '/etc/neutron/neutron.conf'
AGENT_CONF = '/root/guest-agent.conf'
HOST = 'guest-agent'
OLD = '00000000-0000-0000-0000-00000000dead'


def bus():
    env = dict(os.environ, HOME='/var/db/rabbitmq')
    og.as_user('rabbitmq', 'rabbitmqctl add_user neutron', env=env, cwd='/',
               input=og.password('rabbit-neutron') + '\n', text=True)
    og.as_user('rabbitmq',
               'rabbitmqctl set_permissions neutron ".*" ".*" ".*"',
               env=env, cwd='/')
    url = 'transport_url = rabbit://neutron:%s@127.0.0.1:5672/' \
        % og.password('rabbit-neutron')
    og.configure(CONF, [('transport_url = fake:/', url)])
    with open(os.open(AGENT_CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                      0o600), 'w') as f:
        # An agent waits as long as its report_interval for an answer.
        f.write('[DEFAULT]\n%s\nhost = %s\nrpc_response_timeout = 20\n'
                '[AGENT]\nreport_interval = 20\n' % (url, HOST))
    demo = og.tok('demo', 'demo')
    net = og.must(201, 'POST', og.NEUTRON + '/networks', demo,
                  {'network': {'name': 'rpc'}})['network']['id']
    port = og.must(201, 'POST', og.NEUTRON + '/ports', demo,
                   {'port': {'network_id': net}})['port']['id']
    og.remember(rpc_port=port)
    og.check('neutron-is-told-the-bus', True)


def agent():
    """The two RPC clients of Neutron's agents."""
    from neutron.agent import rpc
    from neutron.common import config
    from neutron.conf.agent import common
    from neutron_lib import context
    from neutron_lib.agent import topics
    from oslo_config import cfg
    config.register_common_config_options()
    common.register_agent_state_opts_helper(cfg.CONF)
    config.init(['--config-file', AGENT_CONF])
    return (context.get_admin_context_without_session(),
            rpc.PluginReportStateAPI(topics.REPORTS),
            rpc.PluginApi(topics.PLUGIN))


STATE = {'binary': 'guest-agent', 'host': HOST, 'topic': 'N/A',
         'agent_type': 'Guest agent', 'configurations': {},
         'start_flag': True}


def agents():
    return og.must(200, 'GET', og.NEUTRON + '/agents?host=' + HOST,
                   og.tok('admin', 'admin'))['agents']


def unanswered():
    from oslo_messaging import MessagingTimeout
    context, reports, _ = agent()
    try:
        answer = reports.report_state(context, dict(STATE), use_call=True)
    except MessagingTimeout:
        answer = MessagingTimeout
    og.check('neutron-control-no-answer-without-the-rpc-server',
             answer is MessagingTimeout, answer)
    og.check('neutron-control-does-not-know-the-agent', not agents())


def answered():
    from oslo_messaging import MessagingTimeout
    context, reports, plugin = agent()

    def alive():
        try:
            return reports.has_alive_neutron_server(context)
        except MessagingTimeout:
            return False
    og.wait('RPC server answers', 120, alive)
    before = time.time()
    answer = reports.report_state(context, dict(STATE), use_call=True)
    og.check('neutron-answers-the-report-of-an-agent',
             answer in ('new', 'alive', 'revived'), answer)
    found = agents()
    og.check('neutron-lists-the-agent-as-alive', len(found) == 1 and
             found[0]['alive'], found)
    port = og.state()['rpc_port']
    data = plugin.get_device_details(context, port, HOST, HOST)
    og.check('neutron-answers-for-a-port', data.get('device') == port and
             time.time() - before < 60, data)


def sql(statement):
    return og.status_of('mariadb', '-N', 'neutron', '-e', statement)


def left():
    found = sql("SELECT COUNT(*) FROM reservations WHERE id = '%s'" % OLD)
    assert found.returncode == 0, found.stdout
    return int(found.stdout)


def reservation():
    """An expired reservation, as an interrupted request leaves it."""
    made = sql("INSERT INTO reservations (id, project_id, expiration) VALUES "
               "('%s', 'guest', UTC_TIMESTAMP() - INTERVAL 1 HOUR)" % OLD)
    og.check('neutron-has-an-expired-reservation', left() == 1, made.stdout)


def reservation_stays():
    og.check('neutron-control-reservation-stays-without-the-service',
             left() == 1)


def reservation_goes():
    og.wait('the reservation is removed', 300, lambda: left() == 0)
    og.check('neutron-removes-the-expired-reservation', True)


og.main({f.__name__: f for f in (bus, unanswered, answered, reservation,
                                 reservation_stays, reservation_goes)})
